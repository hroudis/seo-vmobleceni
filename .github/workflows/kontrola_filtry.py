#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Předběžná kontrola před ostrým během (bez stahování feedu, bez AI, bez zápisu čehokoli).
Spouští se v GitHub Actions jako první krok. Když něco nesedí, workflow se zastaví dřív, než sáhne na data.

Kontroluje:
  1. že v repozitáři jsou všechny soubory pod správnými jmény (a že nezůstaly kopie typu „soubor (1).py“),
  2. že se moduly načtou, pravidla filtry-pravidla.csv jsou čitelná a regexy správně,
  3. že tabulky barev a velikostí mají správnou hlavičku,
  4. že se nové názvy filtrů nekryjí s parametry, které se nesmí přepsat,
  5. že pravidla dávají očekávané výsledky na několika vzorových produktech (kontrolní příklady),
  6. že hlavičky pro Mergado vypadají podle očekávání.
"""
import os
import re
import sys
import glob

errors, warns = [], []


def err(m):
    errors.append(m)
    print("✗ " + m)


def ok(m):
    print("✓ " + m)


# 1. soubory
required = ["generate_filters.py", "filtry_kategorie.py", "generate_meta.py", "filtry-pravidla.csv",
            "filtry-barvy.csv", "filtry-velikosti.csv", ".github/workflows/filtry.yml"]
for f in required:
    if os.path.exists(f):
        ok(f"soubor {f}")
    else:
        err(f"chybí soubor {f}")
dupes = [p for p in glob.glob("*") if re.search(r" \(\d+\)\.", p)]
for p in dupes:
    err(f"soubor „{p}“ má v názvu „(1)“ apod. — přejmenuj ho (smaž „ (1)“) nebo smaž, pokud je tam duplicitně")

if errors:
    sys.exit("KONTROLA SELHALA (soubory) — viz ✗ výše")

# 2. moduly a pravidla
sys.path.insert(0, os.getcwd())
try:
    import filtry_kategorie as fk
    ok("filtry_kategorie.py se načetl")
    rules = fk.load_rules()
    ok(f"filtry-pravidla.csv: {len(rules)} pravidel, regexy v pořádku")
except SystemExit as e:
    err(f"pravidla: {e}")
    rules = []
except Exception as e:  # noqa
    err(f"chyba při načtení modulu: {e!r}")
    rules = []

try:
    import generate_filters as gf  # noqa  (načtení jen ověří syntaxi, nic nespouští)
    ok("generate_filters.py se načetl")
except SystemExit as e:
    err(f"generate_filters.py: {e}")
except Exception as e:  # noqa
    err(f"generate_filters.py se nenačetl: {e!r}")

if errors:
    sys.exit("KONTROLA SELHALA — viz ✗ výše")

# 3. tabulky
for path, nm in (("filtry-barvy.csv", "barvy"), ("filtry-velikosti.csv", "velikosti")):
    try:
        gf.read_table(path, gf.BASE_COLORS if nm == "barvy" else None)
        ok(f"tabulka {path} má správný formát")
    except SystemExit as e:
        err(f"{path}: {e}")

# 4. názvy filtrů
names = list(fk.DISPLAY.values())
if len(set(n.lower() for n in names)) != len(names):
    err("DISPLAY: dva filtry mají stejný název")
for n in names:
    if n.lower() in ("nabízené barvy", "vaše velikost", "složení", "kolekce", "druh oblečení", "délka", "rukávy", "výstřih"):
        err(f"DISPLAY: název „{n}“ se kryje s existujícím parametrem a přepsal by ho")
for col in fk.ALL_COLUMNS:
    if col not in fk.DISPLAY:
        err(f"DISPLAY: chybí název pro {col}")
for g, cols in fk.GROUP_FILTERS.items():
    for c in cols:
        if c not in fk.FILTERS:
            err(f"skupina {g}: neznámý filtr {c}")
ok("názvy filtrů jsou jedinečné a nekryjí se s existujícími parametry")

# 5. kontrolní příklady (produkt -> očekávané hodnoty)
SAMPLES = [
    ({"name": "Šaty košilové krátký rukáv dámské (S/M ONE SIZE) ITALSKÁ MÓDA IMWD212839/DR khaki",
      "category": "Oblečení dámské > Šaty",
      "info": {"Složení": ["100% Polyester"], "Výstřih": ["košilový"], "Rukávy": ["Krátký rukáv"],
               "Kolekce": ["Jaro-léto"], "Druh oblečení": ["Šaty"], "Délka": ["dlouhé - maxi"]}},
     {"TYP_PRODUKTU": "Košilové", "HLAVNI_MATERIAL": "Polyester", "SEZONA": "Jaro/léto", "DELKA": "Maxi",
      "RUKAVY": "Krátký rukáv", "VYSTRIH": "Košilový"}),
    ({"name": "Kalhoty dlouhé dámské nadrozměr (L/XL-2XL) MIEGO MIE2611063/DU",
      "category": "Nadměrné velikosti > Kalhoty",
      "info": {"Složení": ["95 % polyester 5 % elastan"], "Kolekce": ["Celoroční"], "Druh oblečení": ["KALHOTY"]}},
     {"TYP_PRODUKTU": "Klasické kalhoty", "HLAVNI_MATERIAL": "Polyester", "SEZONA": "Celoroční"}),
    ({"name": "Bunda Zimní nadrozměr (2XL-7XL) ROSE93WC122-5/DUR",
      "category": "Oblečení dámské > Bundy, kabáty,vesty a saka > Kabáty dámské > Kabáty zimní",
      "info": {"Složení": ["100% Polyester"], "Rukávy": ["Dlouhý rukáv"], "Kolekce": ["Podzim-zima"],
               "Druh oblečení": ["Bunda"]}},
     {"TYP_PRODUKTU": "Bundy", "HLAVNI_MATERIAL": "Polyester", "SEZONA": "Podzim/zima", "ZATEPLENI": "Zateplené"}),
]
for p, expect in SAMPLES:
    p.update({"id": "x", "visible": True})
    fk.compute([p], rules)
    bad = {k: (p["f"].get(k), v) for k, v in expect.items() if p["f"].get(k) != v}
    if bad:
        err("vzorový produkt „" + p["name"][:40] + "…“ nevyšel: " + ", ".join(f"{k}: je „{a}“, má být „{b}“"
                                                                             for k, (a, b) in bad.items()))
    else:
        ok("vzorový produkt „" + p["name"][:40] + "…“ vyšel podle očekávání")

# 6. hlavičky pro Mergado
h = gf.mhead("Typ produktu")
if h != 'INFORMATION_PARAMETERS | INFORMATION_PARAMETER { NAME = "Typ produktu" } | VALUE':
    err("hlavička pro Mergado vypadá jinak, než se čeká: " + h)
else:
    ok("hlavičky pro Mergado mají očekávaný tvar")

if errors:
    sys.exit(f"KONTROLA SELHALA ({len(errors)} chyb) — viz ✗ výše")
print("\nKONTROLA V POŘÁDKU — můžeš pustit náhled (dry run).")
