#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FILTRY (barva + velikost) pro vmobleceni.cz
===========================================
Náhrada pravidel v Mergadu („MERGADO test - barvy", „Inf. parametr Vaše velikost 1/5–5/5").

Z variant každého produktu (PARAMETER Barva / Velikost) vyrobí hodnoty pro
filtrovací parametry:
  - „Nabízené barvy"  = základní barvy (černá, modrá, zelená…)
  - „Vaše velikost"   = rozložené velikosti (S/M/L -> S, M, L; 42-46 -> 42, 44, 46)

Původní barvy a velikosti variant se NEMĚNÍ — mění se jen to, co se ukazuje ve filtru.

Jak se barva převádí (v tomto pořadí):
  1. tabulka filtry-barvy.csv (ruční úpravy mají vždy přednost),
  2. slovník klíčových slov ve skriptu („tmavě modrá" -> modrá, „vínová" -> červená),
  3. AI (Haiku) — jen pro hodnoty, které nezná ani tabulka, ani slovník.
Nové hodnoty z kroku 2 a 3 se do tabulky DOPÍŠOU (sloupec zdroj = slovnik / AI),
takže se dají zkontrolovat a opravit. Příští běh už je bere z tabulky.

Velikosti převádí parser (lomítka, rozsahy, XXL = 2XL, UNI = ONE SIZE…).
Výjimky jdou zapsat do filtry-velikosti.csv.

Výstupy (output/):
  mergado-filtry.csv     — @id;NABIZENE_BARVY;VASE_VELIKOST (pro Mergado: Import datového souboru)
  filtry-kontrola.html   — přehled převodů a rozdílů proti současnému stavu ve feedu
"""

import os
import re
import csv
import filtry_kategorie as fk
import json
import html
import collections
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime

from generate_meta import fetch_feed, log, API_URL

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
FEED_URL = os.environ.get("FEED_URL", "").strip()
FEED_FILE = os.environ.get("FEED_FILE", "").strip()      # lokální test: cesta k XML místo URL
MODEL = os.environ.get("MODEL", "claude-haiku-5-5").strip()
DRY_RUN = os.environ.get("DRY_RUN", "false").strip().lower() in ("1", "true", "yes")
USE_AI = os.environ.get("USE_AI", "true").strip().lower() in ("1", "true", "yes")
SEP = os.environ.get("SEPARATOR", "|")                   # oddělovač více hodnot v jedné buňce
FORCE = os.environ.get("FORCE", "false").strip().lower() in ("1", "true", "yes")
MIN_PRODUCTS = int(os.environ.get("MIN_PRODUCTS") or "10000")   # méně produktů ve feedu = podezřelé
MAX_CHANGE = float(os.environ.get("MAX_CHANGE") or "0.15")       # max. podíl změněných řádků proti minulému CSV

COLORS_FILE = "filtry-barvy.csv"
SIZES_FILE = "filtry-velikosti.csv"
OUTPUT_DIR = "output/preview" if DRY_RUN else "output"   # náhled nikdy nepřepíše ostrý výstup

# Povolené hodnoty filtru „Nabízené barvy" (pořadí = pořadí ve výstupu)
BASE_COLORS = ["černá", "bílá", "šedá", "béžová", "hnědá", "červená", "růžová", "fialová",
               "modrá", "tyrkysová", "zelená", "žlutá", "oranžová", "stříbrná", "vícebarevná"]

# Slovník: kořen slova -> základní barva. Rozhoduje kořen, který je v názvu NEJVÍC VLEVO
# („růžová lososová" -> růžová, „oranžová lososová" -> oranžová).
COLOR_STEMS = [
    ("tyrkys", "tyrkysová"),
    ("čern", "černá"), ("bíl", "bílá"),
    ("stříbr", "stříbrná"), ("šed", "šedá"), ("antracit", "šedá"), ("grafit", "šedá"),
    ("béž", "béžová"), ("šampaň", "béžová"), ("písk", "béžová"), ("tělov", "béžová"),
    ("mandl", "béžová"), ("smetan", "béžová"), ("krém", "béžová"), ("ecru", "béžová"),
    ("hněd", "hnědá"), ("čokolád", "hnědá"), ("camel", "hnědá"), ("karamel", "hnědá"),
    ("taupe", "hnědá"), ("kávov", "hnědá"), ("opal", "hnědá"),
    ("červen", "červená"), ("vínov", "červená"), ("bordo", "červená"), ("bordó", "červená"),
    ("třešň", "červená"), ("granát", "červená"), ("cihl", "červená"),
    ("růž", "růžová"), ("fuchsi", "růžová"), ("malin", "růžová"), ("lososov", "růžová"),
    ("meruňk", "růžová"), ("pudrov", "růžová"), ("jahod", "růžová"),
    ("fial", "fialová"), ("purpur", "fialová"), ("lila", "fialová"), ("levand", "fialová"),
    ("modr", "modrá"), ("azur", "modrá"), ("safír", "modrá"), ("džín", "modrá"),
    ("petrolej", "modrá"), ("navy", "modrá"), ("holub", "modrá"),
    ("zelen", "zelená"), ("khaki", "zelená"), ("oliv", "zelená"), ("mint", "zelená"),
    ("mentol", "zelená"), ("smaragd", "zelená"), ("lipov", "zelená"), ("limet", "zelená"),
    ("hrášk", "zelená"), ("kiwi", "zelená"), ("maskáč", "zelená"),
    ("žlut", "žlutá"), ("hořčic", "žlutá"), ("okr", "žlutá"), ("zlat", "žlutá"),
    ("oranž", "oranžová"),
    ("květ", "vícebarevná"), ("mix", "vícebarevná"), ("pruh", "vícebarevná"),
    ("puntík", "vícebarevná"), ("puntik", "vícebarevná"), ("leopard", "vícebarevná"),
    ("vzor", "vícebarevná"), ("barevn", "vícebarevná"),
]

# obuv, ponožky, punčochy: rozsah velikostí se rozkládá po 1 (ne po 2 jako u oděvů). Hledá se v kategorii i v názvu.
FOOT = re.compile(r"obuv|boty|ponož|punč|podkolen|silonk|nadkolen|kotník|žabk|pantofl|sandál|papuč|tenisk")

SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL"] + [f"{i}XL" for i in range(2, 12)]
SIZE_WORDS = re.compile(r"^(XXS|XS|S|M|L|XL|[2-9]XL|1[01]XL)$")


# ---------------------------------------------------------------- tabulky
def read_table(path, allowed=None):
    """puvodni;filtr;zdroj -> {puvodni_lower: (puvodni, [filtr...], zdroj)}
    allowed = povolené hodnoty ve sloupci filtr (u barev BASE_COLORS) — překlep v ruční úpravě skončí chybou."""
    out = {}
    if not os.path.exists(path):
        return out
    try:
        open(path, encoding="utf-8-sig").read()
        enc = "utf-8-sig"
    except UnicodeDecodeError:
        enc = "cp1250"                  # český Excel „CSV oddělený středníky"
    with open(path, encoding=enc, newline="") as f:
        head = f.readline()
        if "puvodni" not in head or ";" not in head:
            # např. Excel uložil CSV s čárkami nebo v jiném kódování — raději skončit než přepsat tabulku
            raise SystemExit(f"CHYBA: {path} má neočekávanou hlavičku ({head.strip()[:60]!r}). "
                             "Očekávám středník a sloupce puvodni;filtr;zdroj. Oprav soubor (CSV UTF-8, oddělovač středník).")
        f.seek(0)
        for r in csv.DictReader(f, delimiter=";"):
            key = (r.get("puvodni") or "").strip()
            if not key:
                continue
            vals = [v.strip() for v in (r.get("filtr") or "").split("|") if v.strip()]
            if allowed is not None:
                bad = [v for v in vals if v not in allowed]
                if bad:
                    raise SystemExit(f"CHYBA: {path}: u {key!r} je neplatná hodnota {bad}. "
                                     f"Povolené: {', '.join(allowed)}")
            out[key.lower()] = (key, vals, (r.get("zdroj") or "ručně").strip())
    return out


def write_table(path, table):
    """Řazení je stabilní (ruční řádky první, pak abecedně) a bez počtů — commit vznikne jen při skutečné změně."""
    rows = sorted(table.values(), key=lambda t: (t[2] != "ručně", t[0].lower()))
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["puvodni", "filtr", "zdroj"])
        for key, vals, src in rows:
            w.writerow([key, "|".join(vals), src])


# ---------------------------------------------------------------- barvy
def color_by_stems(value):
    """Vrátí seznam základních barev, [] = záměrně bez barvy, None = nevím."""
    v = value.strip().lower()
    if v.startswith("_mix"):
        return ["vícebarevná"]
    if not v or v == "0" or v.startswith("_") or "poznámk" in v:
        return []                       # _barva viz foto, _vypište do poznámky… -> do filtru nic
    v = re.sub(r"\S*\d\S*", "", v).strip()  # „sv. vínová 52/54/56" -> „sv. vínová"
    if not v or re.match(r"^(xxs|xs|s|m|l|xl|uni|one size)(/|$)", v):
        return []                       # do barvy omylem zapsaná velikost
    # složené: „černo-bílá", „zelená/černá", „bílo-černo-červená" -> více barev
    parts = [x.strip() for x in re.split(r"\s*[/+]\s*|-", v) if x.strip()]
    if len(parts) > 1:
        found = []
        for part in parts:
            if part.endswith("o"):
                part = part[:-1] + "á"          # černo -> černá
            r = color_by_stems(part)
            if r is None:
                return None
            found.extend(r)
        return list(dict.fromkeys(found)) or None
    hits = []
    for stem, base in COLOR_STEMS:
        i = v.find(stem)
        if i >= 0:
            hits.append((i, base))
    if not hits:
        return None
    hits.sort()
    return [hits[0][1]]


def ai_colors(values):
    """Jedno volání Haiku pro všechny neznámé barvy -> {hodnota: [barvy]}."""
    prompt = (
        "Jsi asistent e-shopu s oblečením. Převeď názvy barev variant na základní barvy pro filtr.\n"
        f"Povolené základní barvy: {', '.join(BASE_COLORS)}.\n"
        "Pravidla: vícebarevné kombinace = víc barev (např. černo-bílá -> černá, bílá); "
        "vzory (květy, pruhy, leopard) = vícebarevná; když hodnota není barva (velikost, poznámka), vrať [].\n"
        "Odpověz POUZE validním JSON bez markdownu ve tvaru {\"hodnota\": [\"barva\", ...]}.\n\n"
        "Hodnoty:\n" + "\n".join(f"- {v}" for v in values))
    payload = {"model": MODEL, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]}
    if not re.search(r"-4-|-4$|-3-", MODEL):
        payload["thinking"] = {"type": "disabled"}
    req = urllib.request.Request(API_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": API_KEY,
                                          "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    text = text[text.find("{"): text.rfind("}") + 1]
    res = json.loads(text)
    out = {}
    for k, v in res.items():
        vals = [x.strip().lower() for x in (v if isinstance(v, list) else [v]) if isinstance(x, str)]
        out[k.strip().lower()] = [x for x in vals if x in BASE_COLORS]
    return out


# ---------------------------------------------------------------- velikosti
def norm_size_token(t):
    t = t.strip().upper().replace(" ", "")
    t = {"XXL": "2XL", "XXXL": "3XL", "XXXXL": "4XL", "X2XL": "2XL", "2LX": "2XL",
         "UNI": "ONE SIZE", "ONESIZE": "ONE SIZE", "OVERSIZE": "ONE SIZE",
         "UNIVERZÁLNÍ": "ONE SIZE"}.get(t, t)
    return t


def expand_range(a, b, step1):
    a, b = norm_size_token(a), norm_size_token(b)
    if a in SIZE_ORDER and b in SIZE_ORDER:
        i, j = SIZE_ORDER.index(a), SIZE_ORDER.index(b)
        return SIZE_ORDER[i:j + 1] if i <= j else None
    if a.isdigit() and b.isdigit():
        x, y = int(a), int(b)
        if x >= 62 and y > x:
            return [f"{x}-{y}"]             # dětská výška (116-152) — necháme jako rozsah
        if not (x < y <= x + 30):
            return None
        step = 1 if step1 or x % 2 or y % 2 else 2
        return [str(n) for n in range(x, y + 1, step)]
    return None


def parse_size(value, category):
    """Vrátí seznam velikostí pro filtr, [] = nepatří do filtru, None = neumím."""
    v = value.strip()
    if not v or v == "0" or v.startswith("_"):
        return []
    if re.fullmatch(r"[A-Da-d]", v):
        return [v.upper()]                                # košíčky podprsenek
    low = v.lower()
    if re.search(r"let|roky|rok\b|měsíc|mesic|cm\b|cm$", low):
        return [re.sub(r"\s+", " ", v).strip()]          # dětské / obvod hlavy — necháme jak je
    if not re.search(r"\d|xs|\bs\b|\bm\b|\bl\b|xl|uni|one|size", low):
        return []                                         # barva zapsaná do velikosti apod.
    step1 = bool(FOOT.search(category.lower()))
    out = []
    for part in re.split(r"[/,;]", v):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\w+)\s*-\s*(\w+)$", part)
        if m and not (part.upper() in SIZE_ORDER):
            r = expand_range(m.group(1), m.group(2), step1)
            if r is None:
                return None
            out.extend(r)
            continue
        t = norm_size_token(part)
        if SIZE_WORDS.match(t) or t == "ONE SIZE" or re.match(r"^\d{1,3}$", t) or re.match(r"^[A-D]$", t):
            out.append(t)
        else:
            return None
    return list(dict.fromkeys(out))


def size_sort_key(s):
    if s in SIZE_ORDER:
        return (0, SIZE_ORDER.index(s), "")
    if s == "ONE SIZE":
        return (1, 0, "")
    if s.isdigit():
        return (2, int(s), "")
    return (3, 0, s)


# ---------------------------------------------------------------- feed
def read_products(data):
    """Z Mergado feedu (formát Shoptet kompletní) vrátí produkty s barvami a velikostmi variant."""
    prods = []
    import io
    for _, el in ET.iterparse(io.BytesIO(data)):
        if el.tag != "SHOPITEM":
            continue
        pid = el.get("id") or ""
        if not pid:
            el.clear()
            continue
        cat = (el.findtext("CATEGORIES/DEFAULT_CATEGORY") or el.findtext("CATEGORIES/CATEGORY") or "").strip()
        colors, sizes = [], []
        for var in (el.findall("VARIANTS/VARIANT") or []):
            vc = vs = ""
            for p in var.findall("PARAMETERS/PARAMETER"):
                n = (p.findtext("NAME") or "").strip()
                val = (p.findtext("VALUE") or "").strip()
                if n == "Barva":
                    vc = val
                elif n == "Velikost":
                    vs = val
            # dodavatel někdy prohodí hodnoty (Velikost = „tmavě modrá", Barva = „M/L/XL") — opravit jen když je to jasné
            if vs and color_by_stems(vs) and not parse_size(vs, "") and vc and parse_size(vc, "") \
                    and not color_by_stems(vc):
                vc, vs = vs, vc
            if vc:
                colors.append(vc)
            if vs:
                sizes.append(vs)
        info = {}
        for ip in el.findall("INFORMATION_PARAMETERS/INFORMATION_PARAMETER"):
            info[(ip.findtext("NAME") or "").strip()] = [(x.text or "").strip() for x in ip.findall("VALUE")]
        # produkty BEZ variant mají barvu/velikost jen jako informační parametr
        if not colors:
            colors = [x for x in info.get("Barva", []) if x]
        if not sizes:
            sizes = [x for x in info.get("Velikost", []) if x]
        prods.append({
            "id": pid,
            "name": (el.findtext("NAME") or "").strip(),
            "category": cat,
            "visible": (el.findtext("VISIBILITY") or "") == "visible",
            "colors": list(dict.fromkeys(colors)),
            "sizes": list(dict.fromkeys(sizes)),
            "info": info,
            "cur_colors": info.get("Nabízené barvy", []),
            "cur_sizes": info.get("Vaše velikost", []),
        })
        el.clear()
    return prods


def mhead(name, pos=None):
    """Hlavička sloupce v zápisu, který Mergado pro Shoptet feed používá (INFORMATION_PARAMETER s NAME a VALUE).
    Více hodnot jednoho parametru = stejná cesta s @@POSITION. Sloupce „NABIZENE_BARVY“ a „VASE_VELIKOST“
    (hodnoty spojené „|“) mají hlavičku, kterou Mergado ignoruje — jsou tam jen pro kontrolu a porovnání."""
    base = f'INFORMATION_PARAMETERS | INFORMATION_PARAMETER {{ NAME = "{name}" }} | VALUE'
    if pos is None or pos == 1:
        return base
    return base + f' {{ @@POSITION = {pos} }}'


# ---------------------------------------------------------------- hlavní běh
def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    if FEED_FILE:
        data = open(FEED_FILE, "rb").read()
    elif FEED_URL:
        data = fetch_feed(FEED_URL)
    else:
        raise SystemExit("Chybí FEED_URL (nebo FEED_FILE pro lokální test).")
    prods = read_products(data)
    log(f"Produktů ve feedu: {len(prods)} (viditelných {sum(p['visible'] for p in prods)})")
    if len(prods) < MIN_PRODUCTS and not FORCE:
        raise SystemExit(f"CHYBA: feed má jen {len(prods)} produktů (limit {MIN_PRODUCTS}) — nezapisuji nic. "
                         "Zkontroluj feed v Mergadu (nebo FORCE=true, pokud je to záměr).")
    if not any(p["colors"] or p["sizes"] for p in prods):
        raise SystemExit("CHYBA: žádný produkt nemá Barvu ani Velikost — změnil se formát feedu? Nezapisuji nic.")

    color_counts = collections.Counter(c.lower() for p in prods for c in p["colors"])
    size_counts = collections.Counter(s.lower() for p in prods for s in p["sizes"])

    # ---- barvy: tabulka -> slovník -> AI
    ctab = read_table(COLORS_FILE, allowed=BASE_COLORS)
    originals = {}
    for p in prods:
        for c in p["colors"]:
            originals.setdefault(c.lower(), c)
    unknown, ai_new = [], []
    for low, orig in originals.items():
        if low in ctab:
            continue
        r = color_by_stems(orig)
        if r is None:
            unknown.append(orig)
        else:
            ctab[low] = (orig, r, "slovnik")
    if unknown:
        log(f"Barvy, které nezná tabulka ani slovník: {len(unknown)}")
        if USE_AI and API_KEY and not DRY_RUN:
            for i in range(0, len(unknown), 50):          # dávky po 50, ať se odpověď neusekne
                chunk = unknown[i:i + 50]
                try:
                    res = ai_colors(chunk)
                    for orig in chunk:
                        if res.get(orig.lower()):             # prázdný/nepovolený výsledek se NEukládá natrvalo
                            ctab[orig.lower()] = (orig, res[orig.lower()], "AI")
                            ai_new.append(orig)
                    log(f"  AI zařadila {sum(1 for u in chunk if u.lower() in res)} z {len(chunk)} hodnot")
                except Exception as e:
                    log(f"  ⚠ AI selhala ({e}) — dávka zůstane nezařazená")
        else:
            log("  AI se nevolá (DRY_RUN / USE_AI=false / chybí klíč) — zůstávají nezařazené")
    unresolved = sorted(orig for low, orig in originals.items() if low not in ctab)
    if not DRY_RUN:
        write_table(COLORS_FILE, ctab)

    # ---- velikosti: výjimky v tabulce -> parser
    stab = read_table(SIZES_FILE)
    bad_sizes = collections.Counter()

    def sizes_for(p):
        out = []
        for s in p["sizes"]:
            t = stab.get(s.lower())
            r = t[1] if t else parse_size(s, p["category"] + " " + p["name"])
            if r is None:
                bad_sizes[s] += 1
                continue
            out.extend(r)
        return sorted(dict.fromkeys(out), key=size_sort_key)

    def colors_for(p):
        out = []
        for c in p["colors"]:
            t = ctab.get(c.lower())
            if t:
                out.extend(t[1])
        return [b for b in BASE_COLORS if b in out]

    rows, diffs = [], []
    for p in prods:
        nc, ns = colors_for(p), sizes_for(p)
        p["new_colors"], p["new_sizes"] = nc, ns
        if not p["colors"] and not p["sizes"]:
            continue
        rows.append([p["id"], SEP.join(nc), SEP.join(ns)])
        oc = {x.lower() for x in p["cur_colors"]}
        os_ = {x.upper() for x in p["cur_sizes"]}
        if p["visible"] and (oc != set(nc) or os_ != set(ns)):
            diffs.append(p)

    # ---- filtry podle kategorií (typ produktu, střih, délka, rukávy, výstřih, materiál, kolekce)
    krules = fk.load_rules()
    kstat = fk.compute(prods, krules)
    byid = {p["id"]: p for p in prods}
    rows = [r + [byid[r[0]]["f"][c] for c in fk.ALL_COLUMNS] for r in rows]

    # ---- kontroly před zápisem
    problems = []
    coll = fk.name_collisions(prods)
    if coll:
        problems.append("nové filtry se jmenují stejně jako parametry už ve feedu (hrozí přepsání): " + ", ".join(coll)
                        + " — přejmenuj je v DISPLAY ve filtry_kategorie.py")
    if unresolved:
        problems.append(f"{len(unresolved)} nezařazených barev: " + ", ".join(unresolved[:8]))
    if bad_sizes:
        problems.append(f"{len(bad_sizes)} velikostí, které parser neumí: "
                        + ", ".join(f"{k} ({v})" for k, v in bad_sizes.most_common(8)))
    final = os.path.join("output", "mergado-filtry.csv")
    prev = {}
    if os.path.exists(final):
        with open(final, encoding="utf-8", newline="") as f:
            rd = csv.reader(f, delimiter=";")
            next(rd, None)
            prev = {r[0]: r[1:3] for r in rd if len(r) >= 3}
    changed = sum(1 for r in rows if prev.get(r[0]) != r[1:3]) if prev else 0
    if prev:
        log(f"Změn proti minulému výstupu: {changed} z {len(prev)} ({100 * changed // max(len(prev), 1)} %)")
        if changed > MAX_CHANGE * len(prev):
            problems.append(f"mění se {changed} z {len(prev)} produktů (>{int(MAX_CHANGE * 100)} %)")
        if len(rows) < 0.9 * len(prev):
            problems.append(f"řádků v CSV je o více než 10 % méně než minule ({len(rows)} vs {len(prev)})")
    empty_col = sum(1 for r in rows if not r[1]) / max(len(rows), 1)
    if empty_col > 0.2:
        problems.append(f"{int(empty_col * 100)} % produktů bez barvy ve filtru (limit 20 %)")

    # ---- zápis (slotové sloupce navíc: záloha, kdyby Mergado nerozdělilo hodnoty oddělené „|“)
    max_c = max((len(r[1].split(SEP)) if r[1] else 0 for r in rows), default=0)
    max_s = max((len(r[2].split(SEP)) if r[2] else 0 for r in rows), default=0)
    out = os.path.join(OUTPUT_DIR, "mergado-filtry.csv")
    tmp = out + ".tmp"            # nejdřív do dočasného souboru, na místo ostrého se přesune až po kontrolách
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["@id", "NABIZENE_BARVY", "VASE_VELIKOST"]
                   + [mhead(fk.DISPLAY[c]) for c in fk.ALL_COLUMNS]
                   + [mhead("Nabízené barvy", i) for i in range(1, max_c + 1)]
                   + [mhead("Vaše velikost", i) for i in range(1, max_s + 1)])
        for r in rows:
            cs = r[1].split(SEP) if r[1] else []
            ss = r[2].split(SEP) if r[2] else []
            w.writerow(r + cs + [""] * (max_c - len(cs)) + ss + [""] * (max_s - len(ss)))

    cover_lines = []
    for g in list(fk.GROUP_FILTERS) + ["ostatni"]:
        tot = kstat["total"].get(g, 0)
        if not tot:
            continue
        cols = ["TYP_PRODUKTU"] if g == "ostatni" else fk.GROUP_FILTERS[g]
        parts = [f"{c} {100 * kstat['cover'][g][c] // tot} %" + (" ⚠nízké" if 100 * kstat['cover'][g][c] // tot < 30 else "")
                 for c in cols + fk.ALWAYS]
        cover_lines.append(f"{fk.GROUP_NAMES[g]} ({tot}): " + ", ".join(parts))
    for l in cover_lines:
        log("  pokrytí filtrů – " + l)
    write_report(prods, ctab, color_counts, size_counts, stab, bad_sizes, diffs, problems)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### Filtry barva a velikost\n"
                    f"- produktů v CSV: {len(rows)}, změn proti minulému běhu: {changed}\n"
                    f"- nezařazených barev: {len(unresolved)}, neznámých velikostí: {len(bad_sizes)}\n"
                    + "".join(f"- pokrytí – {l}\n" for l in cover_lines)
                    + "".join(f"- ⚠ {p}\n" for p in problems))
    if ai_new:
        log(f"ℹ AI nově zařadila {len(ai_new)} barev (v tabulce zdroj=AI, zkontroluj): " + ", ".join(ai_new[:10]))
    if problems:
        for p in problems:
            log("⚠ " + p)
        if not DRY_RUN and not FORCE:
            # ostrý běh se špatnými daty NESMÍ přepsat poslední dobré CSV (to zůstává beze změny)
            os.remove(tmp)
            raise SystemExit("CHYBA: ostrý běh zastaven (viz ⚠ výše). Oprav tabulky filtry-barvy.csv / "
                             "filtry-velikosti.csv, nebo spusť s FORCE=true, pokud je změna záměrná.")
    os.replace(tmp, out)
    log(f"Uloženo: {out} ({len(rows)} produktů)")


# ---------------------------------------------------------------- report
def write_report(prods, ctab, color_counts, size_counts, stab, bad_sizes, diffs, problems=()):
    e = lambda s: html.escape(str(s))
    vis = [p for p in prods if p["visible"]]
    no_color = sum(1 for p in vis if p["colors"] and not p["new_colors"])
    no_size = sum(1 for p in vis if p["sizes"] and not p["new_sizes"])
    unresolved = [k for k in color_counts if k not in ctab]

    crow = []
    for key, vals, src in sorted(ctab.values(), key=lambda t: -color_counts.get(t[0].lower(), 0)):
        n = color_counts.get(key.lower(), 0)
        if not n:
            continue
        cls = "warn" if not vals else ("ai" if src == "AI" else "")
        crow.append(f'<tr class="{cls}"><td>{e(key)}</td><td>{e(", ".join(vals) or "— (bez barvy ve filtru)")}</td>'
                    f'<td>{e(src)}</td><td class="n">{n}</td></tr>')
    for k in unresolved:
        crow.append(f'<tr class="bad"><td>{e(k)}</td><td>NEZAŘAZENO</td><td>—</td><td class="n">{color_counts[k]}</td></tr>')

    # velikosti: ukázka převodu pro všechny hodnoty
    srow = []
    seen = {}
    for p in prods:
        for s in p["sizes"]:
            if s.lower() not in seen:
                t = stab.get(s.lower())
                seen[s.lower()] = (s, t[1] if t else parse_size(s, p["category"] + " " + p["name"]), "tabulka" if t else "parser")
    for low, (s, r, src) in sorted(seen.items(), key=lambda x: -size_counts[x[0]]):
        cls = "bad" if r is None else ("warn" if not r else "")
        srow.append(f'<tr class="{cls}"><td>{e(s)}</td><td>{e(", ".join(r) if r else ("NEUMÍM" if r is None else "— (bez velikosti ve filtru)"))}</td>'
                    f'<td>{src}</td><td class="n">{size_counts[low]}</td></tr>')

    drow = []
    for p in diffs[:400]:
        drow.append(f'<tr><td>{e(p["id"])}</td><td>{e(p["name"][:70])}</td>'
                    f'<td><s>{e(", ".join(dict.fromkeys(p["cur_colors"])))}</s><br><b>{e(", ".join(p["new_colors"]))}</b></td>'
                    f'<td><s>{e(", ".join(dict.fromkeys(p["cur_sizes"])))}</s><br><b>{e(", ".join(p["new_sizes"]))}</b></td></tr>')

    page = f"""<!doctype html><html lang="cs"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Filtry – kontrola</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#1d2330;--mut:#667085;--line:#e3e6ea;--bad:#fde2e1;--warn:#fff4d6;--ai:#e6efff}}
@media (prefers-color-scheme:dark){{:root{{--bg:#14161a;--card:#1d2026;--ink:#e8eaee;--mut:#9aa3b2;--line:#2c313a;--bad:#4a1f1f;--warn:#45391a;--ai:#1f2c48}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:16px}}h1{{font-size:20px}}h2{{font-size:17px;margin-top:28px}}
.kpi{{display:flex;gap:10px;flex-wrap:wrap}}.kpi div{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}}
.kpi b{{display:block;font-size:20px}}table{{width:100%;border-collapse:collapse;background:var(--card)}}
td,th{{border-bottom:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}}td.n{{text-align:right}}
tr.bad td{{background:var(--bad)}}tr.warn td{{background:var(--warn)}}tr.ai td{{background:var(--ai)}}
s{{color:var(--mut)}}p.mut{{color:var(--mut)}}input{{padding:6px 8px;width:260px}}
</style></head><body><main>
<h1>Filtry barva + velikost — kontrola převodu</h1>
<p class="mut">Oddělovač hodnot v CSV: „{e(SEP)}“ · slotové sloupce BARVA_n / VEL_n jsou záloha pro Mergado</p>
{"".join('<p style="background:var(--bad);padding:8px 12px;border-radius:8px">⚠ ' + e(x) + '</p>' for x in problems)}
<div class="kpi"><div><b>{len(vis)}</b>viditelných produktů</div><div><b>{len(diffs)}</b>se změní filtr</div>
<div><b>{no_color}</b>bez barvy ve filtru</div><div><b>{no_size}</b>bez velikosti ve filtru</div>
<div><b>{len(unresolved)}</b>nezařazených barev</div><div><b>{len(bad_sizes)}</b>neznámých velikostí</div></div>

<h2>Barvy — převodní tabulka</h2>
<p class="mut">Modře = zařadila AI (zkontroluj), žlutě = do filtru nic, červeně = nezařazeno. Opravy piš do filtry-barvy.csv.</p>
<table><tr><th>Barva varianty</th><th>Ve filtru</th><th>Zdroj</th><th>Variant</th></tr>{"".join(crow)}</table>

<h2>Velikosti — převod</h2>
<p class="mut">Červeně = parser neumí (doplň do filtry-velikosti.csv), žlutě = do filtru nic.</p>
<table><tr><th>Velikost varianty</th><th>Ve filtru</th><th>Zdroj</th><th>Variant</th></tr>{"".join(srow)}</table>

<h2>Produkty, u kterých se filtr změní (prvních 400)</h2>
<p class="mut">Přeškrtnutě = dnes ve feedu (výsledek pravidel Mergada), tučně = nově.</p>
<input id="q" placeholder="Hledat…" oninput="var q=this.value.toLowerCase();document.querySelectorAll('#d tr').forEach(function(r,i){{if(i)r.style.display=r.textContent.toLowerCase().indexOf(q)>=0?'':'none'}})">
<table id="d"><tr><th>@id</th><th>Produkt</th><th>Barvy</th><th>Velikosti</th></tr>{"".join(drow)}</table>
</main></body></html>"""
    path = os.path.join(OUTPUT_DIR, "filtry-kontrola.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    log(f"Uloženo: {path}")


if __name__ == "__main__":
    main()
