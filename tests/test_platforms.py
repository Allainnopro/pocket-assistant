import json
from importlib import resources

from assistant.platforms import DEFAULTS, PLATFORMS, names_for, web_link


def test_defaults_and_kinds():
    assert DEFAULTS == {"play": "youtube", "search": "google"}
    assert names_for("play") == ["youtube", "spotify"]
    assert names_for("search") == ["youtube", "google", "maps", "translate", "shopee", "wikipedia", "github"]


def test_every_template_has_query_and_is_https():
    for p in PLATFORMS.values():
        assert "{q}" in p.web and p.web.startswith("https://")


def test_spec_links():
    assert web_link("youtube", "lo fi") == "https://www.youtube.com/results?search_query=lo%20fi"
    assert web_link("spotify", "Skyfall Adele") == "https://open.spotify.com/search/Skyfall%20Adele"
    assert web_link("google", "a&b") == "https://www.google.com/search?q=a%26b"
    assert web_link("maps", "chợ Bến Thành") == (
        "https://www.google.com/maps/search/?api=1&query=ch%E1%BB%A3%20B%E1%BA%BFn%20Th%C3%A0nh")
    assert web_link("translate", "hello", to="vi") == (
        "https://translate.google.com/?sl=auto&tl=vi&text=hello&op=translate")
    assert web_link("translate", "xin chào") == (
        "https://translate.google.com/?sl=auto&tl=en&text=xin%20ch%C3%A0o&op=translate")
    assert web_link("shopee", "áo") == "https://shopee.vn/search?keyword=%C3%A1o"
    assert web_link("wikipedia", "Ada/Lovelace") == "https://en.wikipedia.org/w/index.php?search=Ada%2FLovelace"
    assert web_link("github", "tauri") == "https://github.com/search?q=tauri"


def test_spotify_app_link_only_for_spotify():
    assert PLATFORMS["spotify"].app == "spotify:search:{q}"
    assert [n for n, p in PLATFORMS.items() if p.app] == ["spotify"]


def test_json_ships_with_the_package():
    raw = json.loads(resources.files("assistant").joinpath("platforms.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in raw["platforms"]] == list(PLATFORMS)
