"""profile.toml: what the radar looks for. Personal, so it is git-ignored;
profile.example.toml shows the shape.

Loaded and validated up front, like config.py. Why so strict? A sign
mistake (a penalty written as +30) would silently push the very roles you
don't want UP the ranking; a typo'd key (outside_hom) would silently be
ignored; drop_subject_patterns = "weekly digest" (no brackets) would split
into single letters and drop EVERY email. All of these fail loudly at
startup instead, with a message saying how to fix them.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError
from .models import OPPORTUNITY_KINDS
from .textnorm import fold

REMOTE_SCOPES = ("anywhere", "home_countries", "no")
AREAS = ("city", "region", "country")
MAX_WEIGHT = 100
# Allowed keys per section; [boost], [penalize] and [aliases] take any keyword.
KEYS = {
    "me": {"level", "levels", "interests", "open_to"},
    "location": {"home", "homes", "outside_home", "remote_ok"},
    "filter": {"drop_sender_domains", "drop_subject_patterns", "drop_promotions"},
    "boost": None,
    "penalize": None,
    "aliases": None,
}


@dataclass(frozen=True)
class Home:
    name: str      # keyword, e.g. "HCMC" (spellings in aliases)
    country: str   # ISO 3166 alpha-2 ("VN"), or "" when unknown (converted old files)
    weight: int    # 0..MAX_WEIGHT, counted when an item is AT this home
    area: str = "city"  # how wide "at home" is: AREAS


@dataclass(frozen=True)
class Profile:
    interests: tuple[str, ...]       # phrases for the model's relevance judgement
    open_to: tuple[str, ...]         # kinds worth showing (OPPORTUNITY_KINDS)
    levels: tuple[str, ...]          # "student", "intern", "fresher", ... (at least one)
    homes: tuple[Home, ...]
    outside_home: int                # weight (<= 0) for work outside home, incl. remote you can't take
    remote_ok: str                   # "anywhere" | "home_countries" | "no"
    boost: dict[str, int]            # keyword -> weight > 0
    penalize: dict[str, int]         # keyword -> weight < 0
    aliases: dict[str, tuple[str, ...]]  # keyword -> other spellings (incl. Vietnamese)
    drop_sender_domains: tuple[str, ...] = ()
    drop_subject_patterns: tuple[str, ...] = ()
    drop_promotions: bool = False    # Gmail "Promotions" tab; off: it held a real game-jam invite

    def spellings(self, keyword: str) -> tuple[str, ...]:
        """The keyword itself plus its aliases, for matching."""
        return (keyword, *self.aliases.get(keyword, ()))

    @property
    def home_names(self) -> tuple[str, ...]:
        return tuple(h.name for h in self.homes)


def load_profile(path: str | Path) -> Profile:
    path = Path(path)
    raw = _read_toml(path)

    for section, value in raw.items():
        if section not in KEYS:
            raise ConfigError(f"{path.name}: unknown section [{section}]; expected one of {sorted(KEYS)}")
        if not isinstance(value, dict):
            raise ConfigError(f"{path.name}: [{section}] must be a section (a [{section}] header), not a value")
        allowed = KEYS[section]
        if allowed is not None and set(value) - allowed:
            raise ConfigError(
                f"[{section}] has unknown key(s) {sorted(set(value) - allowed)}; expected {sorted(allowed)}"
            )

    me, location, filt = raw.get("me", {}), raw.get("location", {}), raw.get("filter", {})
    boost = _weights(raw.get("boost", {}), "boost", positive=True)
    penalize = _weights(raw.get("penalize", {}), "penalize", positive=False)
    clash = {fold(k) for k in boost} & {fold(k) for k in penalize}
    if clash:
        raise ConfigError(f"{sorted(clash)} appear in both [boost] and [penalize]; keep each keyword in one")

    open_to = _str_list(me.get("open_to", list(OPPORTUNITY_KINDS)), "[me] open_to", '["hackathon", "internship"]')
    bad_kinds = [k for k in open_to if k not in OPPORTUNITY_KINDS]
    if bad_kinds:
        raise ConfigError(f"[me] open_to has unknown kinds {bad_kinds}; choose from {list(OPPORTUNITY_KINDS)}")

    remote_ok = _str(location.get("remote_ok", "anywhere"), "[location] remote_ok")
    old_country = ""
    if remote_ok == "vietnam" and "home" in location:  # old files: "vietnam" meant the home's country
        remote_ok, old_country = "home_countries", "VN"
    if remote_ok not in REMOTE_SCOPES:
        hint = ' ("vietnam" is only read together with the old home = "..." key)' if remote_ok == "vietnam" else ""
        raise ConfigError(f'[location] remote_ok must be one of {list(REMOTE_SCOPES)}, not "{remote_ok}"{hint}')
    outside_home = location.get("outside_home", 0)
    if not isinstance(outside_home, int) or isinstance(outside_home, bool) or not -MAX_WEIGHT <= outside_home <= 0:
        raise ConfigError(f"[location] outside_home must be a whole number between -{MAX_WEIGHT} and 0, e.g. -30")
    levels = _levels(me)
    homes = _homes(location, boost, old_country)
    clash = {fold(h.name) for h in homes} & {fold(k) for k in (*boost, *penalize)}
    if clash:
        raise ConfigError(f"{sorted(clash)} are homes and also in [boost] or [penalize]; "
                          "a home's weight goes in its [[location.homes]] table")

    aliases = {k: _str_list(v, f'[aliases] "{k}"', '["Sài Gòn", "TP.HCM"]')
               for k, v in raw.get("aliases", {}).items()}
    known = set(boost) | set(penalize) | {h.name for h in homes}
    stray = [k for k in aliases if k not in known]
    if stray:
        raise ConfigError(f"[aliases] {stray} match no keyword in [boost], [penalize] or a home")

    drop_promotions = filt.get("drop_promotions", False)
    if not isinstance(drop_promotions, bool):
        raise ConfigError("[filter] drop_promotions must be true or false (without quotes)")
    patterns = _str_list(filt.get("drop_subject_patterns", []), "[filter] drop_subject_patterns", '["weekly digest"]')
    short = [p for p in patterns if len(p) < 3]
    if short:
        raise ConfigError(f"[filter] drop_subject_patterns entries must be at least 3 characters: {short}")

    return Profile(
        interests=_str_list(me.get("interests", []), "[me] interests", '["machine learning", "LLM apps"]'),
        open_to=open_to,
        levels=levels,
        homes=homes,
        outside_home=outside_home,
        remote_ok=remote_ok,
        boost=boost,
        penalize=penalize,
        aliases=aliases,
        drop_sender_domains=_domains(filt.get("drop_sender_domains", [])),
        drop_subject_patterns=patterns,
        drop_promotions=drop_promotions,
    )


def _levels(me: dict) -> tuple[str, ...]:
    if "level" in me and "levels" in me:
        raise ConfigError('[me] has both level and levels; keep only levels = ["student"]')
    if "levels" in me:
        levels = _str_list(me["levels"], "[me] levels", '["student", "intern"]')
    else:
        levels = (_str(me.get("level", "student"), "[me] level"),)
    if not levels:
        raise ConfigError('[me] levels is empty; write at least one, e.g. levels = ["student"]')
    return levels


def _homes(location: dict, boost: dict[str, int], old_country: str) -> tuple[Home, ...]:
    """The new [[location.homes]] tables, or the old home = "..." converted (its
    weight moves out of [boost], which is why boost is popped here)."""
    if "home" in location and "homes" in location:
        raise ConfigError("[location] has both home and homes; keep only the [[location.homes]] tables")
    if "home" in location:
        name = _str(location["home"], "[location] home")
        if not name:
            return ()
        key = next((k for k in boost if fold(k) == fold(name)), None)
        return (Home(name, old_country, boost.pop(key, 0) if key is not None else 0),)
    tables = location.get("homes", [])
    if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
        raise ConfigError("[location] homes must be [[location.homes]] tables, each with name, country, weight, area")
    homes, seen = [], set()
    for table in tables:
        extra = set(table) - {"name", "country", "weight", "area"}
        if extra:
            raise ConfigError(f"[[location.homes]] has unknown key(s) {sorted(extra)}; expected name, country, weight, area")
        name = _str(table.get("name", ""), "[[location.homes]] name")
        if not name:
            raise ConfigError('[[location.homes]] needs a name, e.g. name = "HCMC"')
        if fold(name) in seen:
            raise ConfigError(f'[[location.homes]] "{name}" is listed twice; keep one')
        seen.add(fold(name))
        country = _str(table.get("country", ""), "[[location.homes]] country")
        if country and not (len(country) == 2 and country.isascii() and country.isalpha() and country.isupper()):
            raise ConfigError(f'[[location.homes]] "{name}" country must be two capital letters like "VN", not "{country}"')
        weight = table.get("weight", 0)
        if not isinstance(weight, int) or isinstance(weight, bool) or not 0 <= weight <= MAX_WEIGHT:
            raise ConfigError(f'[[location.homes]] "{name}" weight must be a whole number between 0 and {MAX_WEIGHT}')
        area = _str(table.get("area", "city"), "[[location.homes]] area")
        if area not in AREAS:
            raise ConfigError(f'[[location.homes]] "{name}" area must be one of {list(AREAS)}, not "{area}"')
        homes.append(Home(name, country, weight, area))
    return tuple(homes)


def _read_toml(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(
            f"Profile not found: {path}\n"
            "Copy profile.example.toml to profile.toml and fill in your interests."
        )
    data = path.read_bytes().removeprefix(b"\xef\xbb\xbf")  # Notepad's "UTF-8 with BOM"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"{path.name} is not saved as UTF-8. In Notepad: File > Save As > Encoding: UTF-8"
        ) from exc
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid TOML: {exc}") from exc


def _str(value, where: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f'{where} must be text in quotes, e.g. "{where.split()[-1]}"')
    return value.strip()


def _str_list(value, where: str, example: str) -> tuple[str, ...]:
    """A list of non-empty strings. A bare string is the classic mistake: it
    would otherwise be split into single characters."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where} must be a list of texts in square brackets, e.g. {example}")
    items = tuple(v.strip() for v in value)
    if any(not v for v in items):
        raise ConfigError(f"{where} has an empty entry; remove it")
    return items


def _domains(value) -> tuple[str, ...]:
    out = []
    for entry in _str_list(value, "[filter] drop_sender_domains", '["discord.com"]'):
        domain = entry.lower().rsplit("@", 1)[-1]  # "noreply@discord.com" -> "discord.com"
        if "." not in domain:
            raise ConfigError(f'[filter] drop_sender_domains: "{entry}" is not a domain like "discord.com"')
        out.append(domain)
    return tuple(out)


def _weights(table: dict, section: str, positive: bool) -> dict[str, int]:
    out: dict[str, int] = {}
    seen: dict[str, str] = {}
    for keyword, weight in table.items():
        if not keyword.strip():
            raise ConfigError(f"[{section}] has an empty keyword")
        if fold(keyword) in seen:
            raise ConfigError(f'[{section}] "{keyword}" and "{seen[fold(keyword)]}" are the same keyword; keep one')
        seen[fold(keyword)] = keyword
        if not isinstance(weight, int) or isinstance(weight, bool):
            raise ConfigError(f'[{section}] "{keyword}" must be a whole number, e.g. {"20" if positive else "-20"}')
        if positive and not 0 < weight <= MAX_WEIGHT:
            raise ConfigError(f'[boost] "{keyword}" = {weight}: boosts must be between 1 and {MAX_WEIGHT}')
        if not positive and not -MAX_WEIGHT <= weight < 0:
            raise ConfigError(
                f'[penalize] "{keyword}" = {weight}: penalties must be negative, e.g. "{keyword}" = -{abs(weight) or 20}'
            )
        out[keyword] = weight
    return out


def profile_dict(profile: Profile) -> dict:
    """The JSON the dashboard form edits: boosts then penalties, file order kept."""
    return {
        "levels": list(profile.levels),
        "interests": list(profile.interests),
        "open_to": list(profile.open_to),
        "homes": [{"name": h.name, "country": h.country, "weight": h.weight, "area": h.area} for h in profile.homes],
        "outside_home": profile.outside_home,
        "remote_ok": profile.remote_ok,
        "keywords": [{"word": w, "weight": n} for w, n in (*profile.boost.items(), *profile.penalize.items())],
        "aliases": {w: list(a) for w, a in profile.aliases.items()},
        "filter": {
            "drop_sender_domains": list(profile.drop_sender_domains),
            "drop_subject_patterns": list(profile.drop_subject_patterns),
            "drop_promotions": profile.drop_promotions,
        },
    }


def profile_toml(data: dict) -> str:
    """profile.toml text from profile_dict's shape. tomllib only reads TOML, so
    this writes the fixed layout by hand. Every key and string is a quoted
    basic string, so "C++" or "TP.HCM" can't be misread as syntax. The caller
    still runs load_profile on the result: that is where the rules live."""
    keywords = data["keywords"]
    boost = [k for k in keywords if k["weight"] > 0]
    penalize = [k for k in keywords if k["weight"] <= 0]
    known = {k["word"] for k in keywords} | {h["name"] for h in data["homes"]}
    flt = data["filter"]
    lines = [
        "[me]",
        f"levels = {_qlist(data['levels'])}",
        f"interests = {_qlist(data['interests'])}",
        f"open_to = {_qlist(data['open_to'])}",
        "",
        "[location]",
        f"outside_home = {int(data['outside_home'])}",
        f"remote_ok = {_q(data['remote_ok'])}",
        "",
        *(line for h in data["homes"] for line in (
            "[[location.homes]]",
            f"name = {_q(h['name'])}",
            f"country = {_q(h['country'])}",
            f"weight = {int(h['weight'])}",
            f"area = {_q(h['area'])}",
            "",
        )),
        "[boost]",
        *(f"{_q(k['word'])} = {int(k['weight'])}" for k in boost),
        "",
        "[penalize]",
        *(f"{_q(k['word'])} = {int(k['weight'])}" for k in penalize),
        "",
        "[aliases]",
        *(f"{_q(w)} = {_qlist(a)}" for w, a in data["aliases"].items() if w in known),
        "",
        "[filter]",
        f"drop_sender_domains = {_qlist(flt['drop_sender_domains'])}",
        f"drop_subject_patterns = {_qlist(flt['drop_subject_patterns'])}",
        f"drop_promotions = {'true' if flt['drop_promotions'] else 'false'}",
    ]
    return "\n".join(lines) + "\n"


def _q(text: str) -> str:
    """A TOML basic string: escape quote, backslash and control characters."""
    out = []
    for ch in text:
        if ch in ('"', "\\"):
            out.append("\\" + ch)
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _qlist(items) -> str:
    return "[" + ", ".join(_q(i) for i in items) + "]"
