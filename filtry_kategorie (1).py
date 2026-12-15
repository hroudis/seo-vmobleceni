#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Filtry PODLE KATEGORIÍ pro vmobleceni.cz (modul pro generate_filters.py)
=======================================================================
Každá kategorie dostane jen filtry, které dávají smysl (šaty: typ, střih, délka, rukávy,
výstřih; kalhoty: typ, střih; svetry: typ, rukávy, výstřih …) — jako Modivo.

Hodnoty se berou v tomto pořadí (první nalezená vyhrává):
  1. řádky z filtry-pravidla.csv, které čtou existující parametr z feedu (pole = param:Rukávy …),
  2. řádky, které čtou název produktu (pole = nazev).
Pořadí řádků v souboru = priorita. Soubor jde upravovat v GitHubu (jako prompt u popisů).

Formát filtry-pravidla.csv (středník, UTF-8):
  skupina;filtr;hodnota;pole;regex
    skupina = saty | sukne | kalhoty | topy | svetry | bundy | soupravy   (* = všechny)
    filtr   = TYP_PRODUKTU | DELKA | RUKAVY | VYSTRIH | STYL_NOHAVIC | PAS | ZAPINANI | KAPUCE | KAPSY |
              ZATEPLENI | ROZPAREK | PRIZPUSOBENI | VZOR | PRILEZITOST
    hodnota = co se zapíše do filtru (např. Midi)
    pole    = nazev | param:<název parametru ve feedu>
    regex   = regulární výraz, hledá se v malých písmenech (bez „(velikostí)" v názvu)
Prázdná hodnota = „tento produkt nemá tuto hodnotu ve filtru“ (výjimka, zastaví pozdější řádky).

HLAVNÍ MATERIÁL se počítá ze Složení (nejvyšší procento) a SEZONA (z Kolekce) se sjednocuje —
obojí je ve skriptu, ne v CSV.
"""

import os
import re
import csv
import collections

RULES_FILE = "filtry-pravidla.csv"

# povolené filtry (= názvy sloupců ve výstupním CSV)
FILTERS = {k: k for k in ["TYP_PRODUKTU", "DELKA", "RUKAVY", "VYSTRIH", "STYL_NOHAVIC", "PAS", "ZAPINANI", "KAPUCE",
                          "KAPSY", "ZATEPLENI", "ROZPAREK", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"]}
# sloupce, které se počítají vždy (nezávisle na skupině)
ALWAYS = ["HLAVNI_MATERIAL", "SEZONA"]
ALL_COLUMNS = ["TYP_PRODUKTU", "HLAVNI_MATERIAL", "SEZONA", "DELKA", "RUKAVY", "VYSTRIH", "STYL_NOHAVIC", "PAS",
               "ZAPINANI", "KAPUCE", "KAPSY", "ZATEPLENI", "ROZPAREK", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"]

# Názvy nových parametrů pro zákazníka (= hlavičky sloupců v CSV a názvy filtrů v Shoptetu).
# Záměrně se liší od parametrů, které už ve feedu jsou (Délka, Rukávy, Výstřih, Druh oblečení, Složení, Kolekce),
# aby je skript nikdy nepřepsal. Přepisují se jen „Nabízené barvy“ a „Vaše velikost“.
DISPLAY = {
    "TYP_PRODUKTU": "Typ produktu", "HLAVNI_MATERIAL": "Hlavní materiál", "SEZONA": "Sezóna",
    "DELKA": "Délka modelu", "RUKAVY": "Typ rukávů", "VYSTRIH": "Tvar výstřihu", "STYL_NOHAVIC": "Střih nohavic",
    "PAS": "Typ pasu", "ZAPINANI": "Zapínání", "KAPUCE": "Kapuce", "KAPSY": "Kapsy", "ZATEPLENI": "Zateplení",
    "ROZPAREK": "Rozparek", "PRIZPUSOBENI": "Střih a padnutí", "VZOR": "Vzor", "PRILEZITOST": "Příležitost",
}


def name_collisions(products):
    """Názvy nových filtrů, které ve feedu už existují jako parametr (hrozilo by přepsání)."""
    existing = set()
    for p in products:
        existing.update(p.get("info", {}).keys())
    lower = {x.lower() for x in existing}
    return sorted(v for v in DISPLAY.values() if v.lower() in lower)


# Která kategorie patří do které skupiny (regex na cestu „Oblečení dámské > Šaty“, malá písmena).
# Pořadí = priorita. Co nepatří nikam, dostane jen barvu, velikost, materiál, kolekci a typ z „Druh oblečení“.
GROUPS = [
    ("saty",     r"> šaty$|^nadměrné velikosti > šaty"),
    ("sukne",    r"> sukně"),
    ("kalhoty",  r"> (kalhoty|legíny|tepláky|džíny|kraťasy a šortky)"),
    ("topy",     r"> (topy, trička|košile a halenky)|nadměrné velikosti > tuniky"),
    ("svetry",   r"> (svetry a cardigany|mikiny a cardigany)|nadměrné velikosti > (svetry|mikiny)"),
    ("bundy",    r"> bundy, kabáty|nadměrné velikosti > (bundy|kabáty)"),
    ("soupravy", r"> (soupravy|overaly)"),
]

# Které filtry má která skupina (a v jakém pořadí se mají zobrazit)
# Které filtry má která skupina — podle panelu „Všechny filtry“ na Modivu pro danou kategorii
GROUP_FILTERS = {
    "saty":     ["TYP_PRODUKTU", "DELKA", "RUKAVY", "VYSTRIH", "ROZPAREK", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"],
    "sukne":    ["TYP_PRODUKTU", "DELKA", "ROZPAREK", "KAPSY", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"],
    "kalhoty":  ["TYP_PRODUKTU", "STYL_NOHAVIC", "PAS", "DELKA", "KAPSY", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"],
    "topy":     ["TYP_PRODUKTU", "RUKAVY", "VYSTRIH", "DELKA", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"],
    "svetry":   ["TYP_PRODUKTU", "RUKAVY", "VYSTRIH", "DELKA", "KAPUCE", "ZAPINANI", "PRIZPUSOBENI", "VZOR"],
    "bundy":    ["TYP_PRODUKTU", "DELKA", "ZAPINANI", "KAPUCE", "KAPSY", "ZATEPLENI", "PRIZPUSOBENI", "VZOR", "PRILEZITOST"],
    "soupravy": ["TYP_PRODUKTU", "RUKAVY", "DELKA"],
}

GROUP_NAMES = {"saty": "Šaty", "sukne": "Sukně", "kalhoty": "Kalhoty a legíny", "topy": "Topy, trička, halenky",
               "svetry": "Svetry a mikiny", "bundy": "Bundy a kabáty", "soupravy": "Soupravy a overaly",
               "ostatni": "Ostatní (doplňky, obuv, …)"}


NAME_GROUPS = [  # když produkt nemá kategorii: podle prvního slova názvu / „Druh oblečení“
    ("saty", r"^\s*(šaty|šat|minišaty|šatky)"), ("sukne", r"^\s*sukn|^\s*sukň"),
    ("kalhoty", r"^\s*(kalhot|nohavic|legín|džegín|kraťas|šortk|tepláky|rifle)"),
    ("svetry", r"^\s*(svetr|cardigan|mikin)"), ("bundy", r"^\s*(bunda|bundy|kabát|vesta|sako|parka)"),
    ("topy", r"^\s*(tričko|tunika|top |halenka|košile|body|tílko)"), ("soupravy", r"^\s*(souprav|komplet|overal)"),
]


def group_of(category, name=""):
    parts = [x.strip() for x in category.split(">") if x.strip()]
    c = " > ".join(parts[:2]).lower() if len(parts) > 1 or (parts and parts[0].lower().startswith("oblečení")) \
        else (parts[0].lower() if parts else "")
    if not parts:
        n = name.lower()
        for g, rx in NAME_GROUPS:
            if re.search(rx, n):
                return g
        return "ostatni"
    if parts[0].lower().startswith("nadměrné") and len(parts) > 1:
        c = " > ".join(parts[:2]).lower()
    for g, rx in GROUPS:
        if re.search(rx, c):
            return g
    n = name.lower()          # kategorie mimo běžné (sváteční kolekce apod.) -> podle názvu
    for g, rx in NAME_GROUPS:
        if re.search(rx, n):
            return g
    return "ostatni"


# ---------------------------------------------------------------- pravidla
def load_rules(path=RULES_FILE):
    rules = []
    if not os.path.exists(path):
        raise SystemExit(f"CHYBA: chybí {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        head = f.readline()
        if not head.startswith("skupina;filtr;hodnota;pole;regex"):
            raise SystemExit(f"CHYBA: {path}: neočekávaná hlavička ({head.strip()[:60]!r}). "
                             "Očekávám skupina;filtr;hodnota;pole;regex (středník, UTF-8).")
        f.seek(0)
        for n, r in enumerate(csv.DictReader(f, delimiter=";"), start=2):
            if not (r.get("filtr") or "").strip():
                continue
            filtr = r["filtr"].strip()
            if filtr not in FILTERS:
                raise SystemExit(f"CHYBA: {path} řádek {n}: neznámý filtr {filtr!r} (povolené: {', '.join(FILTERS)})")
            try:
                rx = re.compile(r["regex"].strip(), re.I)
            except re.error as e:
                raise SystemExit(f"CHYBA: {path} řádek {n}: špatný regex {r['regex']!r}: {e}")
            pole = r["pole"].strip()
            if any(x not in ("nazev", "kat") and not x.startswith("param:") for x in pole.split("+")):
                raise SystemExit(f"CHYBA: {path} řádek {n}: pole musí být nazev nebo param:<název> (je {pole!r})")
            rules.append({"skupina": r["skupina"].strip(), "filtr": filtr, "hodnota": r["hodnota"].strip(),
                          "pole": pole, "rx": rx, "radek": n})
    return rules


def clean_name(name):
    """Název bez závorek s velikostmi: „Šaty dlouhé (UNI S/L) ITALSKÁ MÓDA“ -> „šaty dlouhé  italská móda“."""
    return re.sub(r"\([^)]*\)", " ", name).lower()


def field_text(product, pole):
    if "+" in pole:
        return " ; ".join(field_text(product, x) for x in pole.split("+"))
    if pole == "nazev":
        return clean_name(product["name"])
    if pole == "kat":
        return product["category"].lower()
    vals = product.get("info", {}).get(pole.split(":", 1)[1], [])
    return " ; ".join(v.lower() for v in vals if v)


def apply_rules(product, group, rules):
    """Vrátí {filtr: hodnota} jen pro filtry dané skupiny. Hodnota '' = zámerně bez hodnoty."""
    out = {}
    wanted = GROUP_FILTERS.get(group, [])
    cache = {}
    for r in rules:
        if r["filtr"] not in wanted or r["filtr"] in out:
            continue
        if r["skupina"] not in ("*", group):
            continue
        t = cache.get(r["pole"])
        if t is None:
            t = cache[r["pole"]] = field_text(product, r["pole"])
        if t and r["rx"].search(t):
            out[r["filtr"]] = r["hodnota"]
    return out


# ---------------------------------------------------------------- hlavní materiál
FIBERS = [  # (regex, název)
    (r"polyester|polyster|poliester|polyeste", "Polyester"),
    (r"bavln|cotton", "Bavlna"),
    (r"viskóz|viskoz|viscos", "Viskóza"),
    (r"polyamid|poliamid|nylon|nailon", "Polyamid"),
    (r"akryl|acryl", "Akryl"),
    (r"elastan|elasthan|elastane|spandex|lycra", "Elastan"),
    (r"\blen\b|lněn|linen", "Len"),
    (r"vln|merino|kašmír|alpak|angor", "Vlna"),
    (r"hedvábí|hedvab|silk", "Hedvábí"),
    (r"polyuretan|polyurethan|\bpu\b|koženk|pvc|umělá kůže", "Koženka"),
    (r"kůže|kuze|leather", "Kůže"),
    (r"modal", "Modal"),
    (r"lyocell|tencel", "Lyocell"),
    (r"bambu|bamboo", "Bambus"),
    (r"papír|papir", "Papír"),
]
_PART = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%\s*([^\d%,;/+]+)")


def main_material(composition_values):
    """Z textu složení (např. „95 % polyester 5 % elastan“) vrátí materiál s nejvyšším podílem, '' když nejde."""
    text = " ".join(composition_values).lower() if composition_values else ""
    if not text or text.strip(" -.") in ("", "neuvedeno", "---"):
        return ""
    best, best_pct = "", -1.0
    for pct, label in _PART.findall(text):
        for rx, name in FIBERS:
            if re.search(rx, label):
                p = float(pct.replace(",", "."))
                if p > best_pct:
                    best, best_pct = name, p
                break
    if best:
        return best
    # bez procent („100% Polyester“ bez mezery projde výše; zde např. „polyester“) -> první rozpoznaný
    for rx, name in FIBERS:
        if re.search(rx, text):
            return name
    return ""


def season(kolekce_values):
    t = " ".join(kolekce_values).lower() if kolekce_values else ""
    if not t or "neuvedeno" in t:
        return ""
    if re.search(r"celoro", t):
        return "Celoroční"
    if re.search(r"jaro.*podzim", t):
        return "Jaro/podzim"
    if re.search(r"jaro|léto|leto", t):
        return "Jaro/léto"
    if re.search(r"podzim|zima", t):
        return "Podzim/zima"
    return ""


def fallback_type(product):
    """Pro skupiny bez pravidel (doplňky, obuv …): „Druh oblečení“ z feedu, jen první písmeno velké."""
    v = (product.get("info", {}).get("Druh oblečení") or [""])[0].strip()
    if not v or len(v) > 30 or re.search(r"\d|---", v):
        return ""
    return v[:1].upper() + v[1:].lower()


# ---------------------------------------------------------------- celý výpočet
def compute(products, rules):
    """Doplní každému produktu p['f'] = {sloupec: hodnota} a p['group']. Vrátí statistiku pokrytí."""
    cover = collections.defaultdict(lambda: collections.Counter())   # group -> filtr -> počet s hodnotou
    total = collections.Counter()
    values = collections.defaultdict(collections.Counter)            # (group, filtr) -> hodnota -> počet
    missing = collections.defaultdict(list)                          # (group, filtr) -> ukázky názvů bez hodnoty
    for p in products:
        g = group_of(p["category"], p["name"])
        p["group"] = g
        f = {c: "" for c in ALL_COLUMNS}
        got = apply_rules(p, g, rules)
        for k, v in got.items():
            f[k] = v
        if g not in GROUP_FILTERS and not f["TYP_PRODUKTU"]:
            f["TYP_PRODUKTU"] = fallback_type(p)
        f["HLAVNI_MATERIAL"] = main_material(p.get("info", {}).get("Složení", []))
        f["SEZONA"] = season(p.get("info", {}).get("Kolekce", []))
        p["f"] = f
        if p["visible"]:
            total[g] += 1
            for col in ALL_COLUMNS:
                if col in ("HLAVNI_MATERIAL", "SEZONA") or col in GROUP_FILTERS.get(g, []) or \
                        (col == "TYP_PRODUKTU" and g not in GROUP_FILTERS):
                    if f[col]:
                        cover[g][col] += 1
                        values[(g, col)][f[col]] += 1
                    elif len(missing[(g, col)]) < 6:
                        missing[(g, col)].append(p["name"][:80])
    return {"cover": cover, "total": total, "values": values, "missing": missing}
