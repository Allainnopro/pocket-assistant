"""profile.toml loading: valid files load, mistakes fail loudly with a helpful message.

Run: pytest
"""

from pathlib import Path

import pytest

from assistant.errors import ConfigError
from assistant.profile import Home, Profile, load_profile, profile_dict, profile_toml

REPO = Path(__file__).resolve().parents[1]

VALID = """
[me]
open_to = ["hackathon", "internship"]
[location]
home = "HCMC"
outside_home = -30
remote_ok = "vietnam"
[boost]
AI = 20
[penalize]
Sales = -20
[aliases]
HCMC = ["Sài Gòn"]
"""


def write(tmp_path, text):
    path = tmp_path / "profile.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _load(tmp_path, text) -> Profile:
    return load_profile(write(tmp_path, text))


def test_the_committed_example_is_always_valid():
    profile = load_profile(REPO / "profile.example.toml")
    assert profile.boost and profile.penalize


def test_a_valid_profile_loads_with_spellings(tmp_path):
    profile = load_profile(write(tmp_path, VALID))
    assert profile.open_to == ("hackathon", "internship")
    assert profile.spellings("HCMC") == ("HCMC", "Sài Gòn")
    assert profile.remote_ok == "home_countries" and profile.outside_home == -30
    assert profile.drop_promotions is False


@pytest.mark.parametrize("broken, message", [
    (VALID.replace("Sales = -20", "Sales = 20"), "penalties must be negative"),
    (VALID.replace("AI = 20", "AI = -20"), "boosts must be between 1"),
    (VALID.replace('"internship"]', '"internships"]'), "unknown kinds"),
    (VALID.replace("[boost]", "[boosts]"), "unknown section"),
    (VALID.replace('HCMC = ["Sài Gòn"]', 'Saigon = ["Sài Gòn"]'), "match no keyword"),
    (VALID.replace('remote_ok = "vietnam"', 'remote_ok = "asia"'), "remote_ok must be one of"),
    (VALID.replace("outside_home = -30", "outside_home = 30"), "outside_home must be a whole number between"),
    (VALID.replace("AI = 20", 'AI = "20"'), "whole number"),
    (VALID + "\n[me\n", "not valid TOML"),
])
def test_mistakes_fail_loudly(tmp_path, broken, message):
    with pytest.raises(ConfigError, match=message):
        load_profile(write(tmp_path, broken))


def test_missing_profile_points_at_the_example(tmp_path):
    with pytest.raises(ConfigError, match="profile.example.toml"):
        load_profile(tmp_path / "profile.toml")


# --- review findings: every easy mistake fails loudly ----------------------------

@pytest.mark.parametrize("extra, message", [
    ('[filter]\ndrop_subject_patterns = "weekly digest"', "must be a list"),     # would split into letters
    ('[filter]\ndrop_subject_patterns = [""]', "empty entry"),                     # would match everything
    ('[filter]\ndrop_subject_patterns = ["ab"]', "at least 3 characters"),
    ('[filter]\ndrop_promotions = "false"', "true or false"),                    # "false" is truthy
    ('[filter]\ndrop_sender_domain = ["discord.com"]', "unknown key"),          # typo'd key
    ('[filter]\ndrop_sender_domains = ["slack"]', "not a domain"),
])
def test_filter_section_mistakes_fail_loudly(tmp_path, extra, message):
    with pytest.raises(ConfigError, match=message):
        load_profile(write(tmp_path, VALID + "\n" + extra + "\n"))


@pytest.mark.parametrize("broken, message", [
    (VALID.replace("outside_home = -30", "outside_hom = -30"), "unknown key"),
    (VALID.replace('HCMC = ["Sài Gòn"]', 'HCMC = "Saigon"'), "must be a list"),
    ("filter = 5\n" + VALID, "must be a section"),
    (VALID.replace("AI = 20", "AI = 20\nai = 10"), "same keyword"),
    (VALID.replace("Sales = -20", "Sales = -20\nai = -5"), "both"),
    (VALID.replace('outside_home = -30', 'outside_home = "minus 30"'), "whole number"),
])
def test_more_mistakes_fail_loudly(tmp_path, broken, message):
    with pytest.raises(ConfigError, match=message):
        load_profile(write(tmp_path, broken))


def test_notepad_files_are_handled(tmp_path):
    path = tmp_path / "profile.toml"
    path.write_bytes(b"\xef\xbb\xbf" + VALID.encode("utf-8"))  # "UTF-8 with BOM"
    assert load_profile(path).boost == {"AI": 20}
    path.write_bytes(VALID.encode("utf-16"))                   # "UTF-16 LE"
    with pytest.raises(ConfigError, match="Save As > Encoding: UTF-8"):
        load_profile(path)


def test_sender_domains_are_normalized(tmp_path):
    profile = load_profile(write(tmp_path, VALID + '\n[filter]\ndrop_sender_domains = [" noreply@Discord.com "]\n'))
    assert profile.drop_sender_domains == ("discord.com",)


def test_the_owners_real_profile_loads_when_present():
    real = REPO / "profile.toml"
    if real.exists():  # git-ignored, so absent on other machines
        load_profile(real)


# --- profile <-> JSON <-> TOML (the dashboard's profile form) --------------------

EXAMPLE = REPO / "profile.example.toml"


def test_round_trip_keeps_odd_weights_and_shared_home_aliases(tmp_path):
    original = load_profile(EXAMPLE)  # HCMC is a home, weight 10
    assert _load(tmp_path, profile_toml(profile_dict(original))) == original


def test_orphan_aliases_are_dropped(tmp_path):
    data = profile_dict(load_profile(EXAMPLE))
    data["keywords"] = [k for k in data["keywords"] if k["word"] != "HCMC"]
    data["homes"] = []
    assert "HCMC" not in _load(tmp_path, profile_toml(data)).aliases


def test_special_keys_and_vietnamese_round_trip(tmp_path):
    data = profile_dict(load_profile(EXAMPLE))
    data["keywords"] += [{"word": "C++", "weight": 5}, {"word": "TP.HCM", "weight": -5}]
    data["aliases"]["TP.HCM"] = ["Sài Gòn"]
    reloaded = _load(tmp_path, profile_toml(data))
    assert reloaded.boost["C++"] == 5 and reloaded.penalize["TP.HCM"] == -5
    assert reloaded.aliases["TP.HCM"] == ("Sài Gòn",)


def test_quotes_backslashes_and_control_characters_round_trip(tmp_path):
    data = profile_dict(load_profile(EXAMPLE))
    data["interests"] = ['say "hi"', "back\\slash", "tab\there"]
    assert _load(tmp_path, profile_toml(data)).interests == tuple(data["interests"])


def test_sections_come_in_a_fixed_order():
    text = profile_toml(profile_dict(load_profile(EXAMPLE)))
    order = [text.index(s) for s in ("[me]", "[location]", "[boost]", "[penalize]", "[aliases]", "[filter]")]
    assert order == sorted(order)


# --- levels, several homes, old shape -------------------------------------------

OLD = """
[me]
level = "student"
[location]
home = "HCMC"
remote_ok = "vietnam"
[boost]
HCMC = 10
AI = 15
[aliases]
HCMC = ["Saigon"]
"""

NEW = """
[me]
levels = ["student", "intern"]
[location]
remote_ok = "home_countries"
[[location.homes]]
name = "HCMC"
country = "VN"
weight = 10
area = "city"
[[location.homes]]
name = "Sydney"
country = "AU"
weight = 5
area = "city"
"""


def test_old_shape_converts(tmp_path):
    p = _load(tmp_path, OLD)
    assert p.levels == ("student",)
    assert p.homes == (Home("HCMC", "VN", 10, "city"),)
    assert p.remote_ok == "home_countries"
    assert "HCMC" not in p.boost and p.boost == {"AI": 15}
    assert p.aliases["HCMC"] == ("Saigon",)


def test_old_home_weight_is_found_whatever_the_case(tmp_path):
    p = _load(tmp_path, '[location]\nhome = "HCMC"\nremote_ok = "anywhere"\n[boost]\nhcmc = 10\nAI = 15\n')
    assert p.homes == (Home("HCMC", "", 10, "city"),)
    assert p.boost == {"AI": 15}


def test_old_home_without_vietnam_has_blank_country(tmp_path):
    p = _load(tmp_path, '[location]\nhome = "Paris"\nremote_ok = "anywhere"\n')
    assert p.homes == (Home("Paris", "", 0, "city"),)


def test_new_shape_loads(tmp_path):
    p = _load(tmp_path, NEW)
    assert [h.name for h in p.homes] == ["HCMC", "Sydney"]
    assert p.home_names == ("HCMC", "Sydney")
    assert p.levels == ("student", "intern")


@pytest.mark.parametrize("text", [
    OLD.replace('level = "student"', 'level = "student"\nlevels = ["intern"]'),
    NEW.replace('["student", "intern"]', "[]"),
    NEW.replace('name = "Sydney"', 'name = "sydney"').replace('name = "HCMC"', 'name = "Sydney"'),
    NEW + '[boost]\nSydney = 5\n',
    NEW.replace('"AU"', '"vn"'),
    NEW.replace('"AU"', '"VNM"'),
    NEW.replace("weight = 5", "weight = -1"),
    NEW.replace("weight = 5", "weight = 101"),
    NEW.replace('area = "city"', 'area = "town"', 1),
    NEW.replace("home_countries", "vietnam"),
    OLD + '[[location.homes]]\nname = "Sydney"\ncountry = "AU"\nweight = 5\narea = "city"\n',
])
def test_refuses(tmp_path, text):
    with pytest.raises(ConfigError):
        _load(tmp_path, text)


def test_aliases_may_name_a_home(tmp_path):
    p = _load(tmp_path, NEW + '[aliases]\nSydney = ["SYD"]\n')
    assert p.aliases["Sydney"] == ("SYD",)


@pytest.mark.parametrize("text", [NEW, OLD])
def test_round_trip(tmp_path, text):
    p = _load(tmp_path, text)
    assert _load(tmp_path, profile_toml(profile_dict(p))) == p
