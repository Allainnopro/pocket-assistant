"""Build app/src/data/places.json from GeoNames (CC BY 4.0, https://www.geonames.org).

Run from the repo root:  .venv/Scripts/python -I scripts/build_places.py
Downloads three files into scripts/.geonames/ (git-ignored) and parses them as
plain data. Writes compact JSON: [{n, c, r?, a, p, alt?}, ...].
"""

import csv
import io
import json
import sys
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://download.geonames.org/export/dump/"
FILES = ["countryInfo.txt", "admin1CodesASCII.txt", "cities15000.zip"]
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "scripts" / ".geonames"
OUT = ROOT / "app" / "src" / "data" / "places.json"
MAX_BYTES = 2_000_000
MAX_ALT = 6
# Size budget (2 MB): small towns get no alternatives, the smallest are left out.
MIN_CITY_POP = 30_000
ALT_MIN_POP = 100_000


def fold(s: str) -> str:
    s = unicodedata.normalize("NFD", s.replace("Đ", "D").replace("đ", "d"))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def is_latin(s: str) -> bool:
    """Latin letters plus space, hyphen, apostrophe and dot; nothing else (no digits, no U+FFFD)."""
    return all(
        c in " -'." or (c.isalpha() and unicodedata.name(c, "").startswith("LATIN")) for c in s
    )


def download() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if not (RAW / name).exists():
            urllib.request.urlretrieve(BASE + name, RAW / name)


def rows(text: str):
    return csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)


def alternatives(name: str, ascii_name: str, raw: str) -> list[str]:
    seen = {fold(name), fold(ascii_name)}
    out = []
    # Native spellings with accents first ("Sài Gòn"), then shortest first.
    for alt in sorted(set(raw.split(",")), key=lambda a: (fold(a) == a.lower(), len(a), a)):
        key = fold(alt)
        # All-caps names are codes (IATA, abbreviations): mostly noise.
        if len(alt) >= 3 and not alt.isupper() and key not in seen and is_latin(alt):
            seen.add(key)
            out.append(alt)
    return out[:MAX_ALT]


def main() -> int:
    download()
    places = []
    countries = {}
    text = (RAW / "countryInfo.txt").read_text(encoding="utf-8")
    for r in rows(text):
        if not r or r[0].startswith("#") or len(r) < 8:
            continue
        countries[r[0]] = r[4]
        places.append({"n": r[4], "c": r[0], "a": "country", "p": int(r[7] or 0)})

    admin1 = {}
    text = (RAW / "admin1CodesASCII.txt").read_text(encoding="utf-8")
    for r in rows(text):
        if len(r) >= 3:
            admin1[r[0]] = r[2]

    with zipfile.ZipFile(RAW / "cities15000.zip") as z:
        text = z.read("cities15000.txt").decode("utf-8")
    cities = []
    region_pop: dict[str, int] = {}
    for r in rows(text):
        if len(r) < 15:
            continue
        cc, region_key, pop = r[8], f"{r[8]}.{r[10]}", int(r[14] or 0)
        if pop < MIN_CITY_POP:
            continue
        region_pop[region_key] = region_pop.get(region_key, 0) + pop
        city = {"n": r[1], "c": cc, "a": "city", "p": pop}
        if region_key in admin1:
            city["r"] = admin1[region_key]
        alt = alternatives(r[1], r[2], r[3]) if pop >= ALT_MIN_POP else []
        if alt:
            city["alt"] = alt
        cities.append(city)

    for key, name in admin1.items():
        if key in region_pop:  # only regions that hold a listed city
            places.append({"n": name, "c": key[:2], "a": "region", "p": region_pop[key]})
    places += cities

    data = json.dumps(places, ensure_ascii=False, separators=(",", ":"))
    size = len(data.encode("utf-8"))
    print(f"{len(places)} places, {size} bytes")
    if size > MAX_BYTES:
        print(f"too big: limit {MAX_BYTES}", file=sys.stderr)
        return 1
    OUT.write_text(data, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
