"""Where play and search go. One list (platforms.json) shared with the laptop and the bar."""

from __future__ import annotations

import json
from importlib import resources
from typing import NamedTuple
from urllib.parse import quote


class Platform(NamedTuple):
    label: str
    kinds: tuple[str, ...]
    web: str
    app: str | None


_RAW = json.loads(resources.files(__package__).joinpath("platforms.json").read_text(encoding="utf-8"))
PLATFORMS: dict[str, Platform] = {
    p["name"]: Platform(p["label"], tuple(p["kinds"]), p["web"], p.get("app")) for p in _RAW["platforms"]
}
DEFAULTS: dict[str, str] = _RAW["defaults"]
LANGUAGE = r"^[a-z]{2}(-[A-Z]{2})?$"


def names_for(kind: str) -> list[str]:
    return [name for name, p in PLATFORMS.items() if kind in p.kinds]


def web_link(name: str, query: str, to: str = "en") -> str:
    return PLATFORMS[name].web.replace("{to}", to).replace("{q}", quote(query, safe=""))
