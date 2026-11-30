"""Dedupe keys and scoring (pure). The profile mirrors your real weights.

Run: pytest
"""

from dataclasses import replace

import pytest

from assistant.models import OPPORTUNITY_KINDS
from assistant.profile import Home, Profile
from assistant.rank import Opportunity, explain, keys, merge, org_key, score, title_key, url_key, words

PROFILE = Profile(
    interests=("Agentic AI", "LLM apps"), levels=("student",), homes=(Home("HCMC", "VN", 20),), outside_home=-30,
    remote_ok="home_countries",
    open_to=tuple(k for k in OPPORTUNITY_KINDS if k != "other"),
    boost={"AI": 20, "FPT": 15, "Internship": 20, "Fresher": 10, "On-site": 10, "Remote": 5,
           "Middle": 5},
    penalize={"Sales": -20, "Tester": -10},
    aliases={"AI": ("trí tuệ nhân tạo",), "HCMC": ("Ho Chi Minh City", "TP.HCM", "Sài Gòn"),
             "Internship": ("intern", "thực tập sinh"), "On-site": ("onsite",), "Sales": ("bán hàng",)},
)


def opp(**changes) -> Opportunity:
    base = dict(kind="internship", title="Backend Developer", organizer="Example Co", deadline=None,
                location=None, mode="unknown", country=None, region=None, home=None,
                eligibility=None, prize_or_pay=None, url=None,
                relevance=50, why="fits")
    return Opportunity(**{**base, **changes})


def points(**changes) -> int:
    return score(opp(**changes), PROFILE)[0]


# --- normalizing and keys --------------------------------------------------------------

def test_vietnamese_accents_and_punctuation_fold_away():
    assert words("Thực tập sinh AI - TP.HCM") == ["thuc", "tap", "sinh", "ai", "tp", "hcm"]
    assert words("Đà Nẵng") == words("da nang") == ["da", "nang"]


def test_title_word_order_doesnt_matter_but_the_year_does():
    assert title_key("AI Hackathon 2026") == title_key("Hackathon AI, 2026")
    assert title_key("Hackathon 2025") != title_key("Hackathon 2026")


@pytest.mark.parametrize("name", [
    "Công ty TNHH ABC", "ABC Co., Ltd", "CÔNG TY TNHH MTV ABC", "Công ty Cổ phần ABC", "ABC JSC", "abc",
])
def test_legal_forms_are_stripped_from_both_ends(name):
    assert org_key(name) == "abc"


def test_legal_form_stripping_keeps_real_names():
    assert org_key("Công ty Cổ phần Tập đoàn Masan") == "masan"
    assert org_key("Co.op Mart") == "co op mart"     # "Co." is a legal form only at the end


@pytest.mark.parametrize("a, b", [
    ("Masan Group", "Tập đoàn Masan"),
    ("ABC Joint Stock Company", "ABC JSC"),
    ("ABC One Member Limited Liability Company", "Công ty TNHH MTV ABC"),
])
def test_english_and_vietnamese_legal_forms_agree(a, b):
    assert org_key(a) == org_key(b)


def test_an_organizer_made_only_of_legal_words_names_nobody():
    assert org_key("Công ty TNHH") == org_key("Ltd") == ""
    assert keys(opp(organizer="Công ty TNHH", url=None), "m3")[0].endswith("|msg:m3")


def test_without_an_organizer_the_link_then_the_email_stands_in():
    a = opp(organizer=None, url="https://www.Jobs.example.com/post/1/?utm_source=mail", title="Tuyển thực tập sinh AI")
    b = opp(organizer=None, url="https://jobs.example.com/post/2", title="Tuyển thực tập sinh AI")
    assert keys(a, "m1")[0] != keys(b, "m1")[0]                  # two unnamed companies don't merge
    assert keys(a, "m1")[0].endswith("|jobs.example.com/post/1")  # the tracking parameter is gone
    assert keys(opp(organizer=None), "m7")[0].endswith("|msg:m7")
    assert url_key("https://EXAMPLE.com/a/") == "example.com/a"


def test_a_link_query_that_names_the_item_is_kept():
    one, two = url_key("https://careers.example.com/jobs/view?jobId=1"), url_key("https://careers.example.com/jobs/view?jobId=2")
    assert one != two and one == "careers.example.com/jobs/view?jobId=1"
    assert url_key("https://x.example.com/a?b=2&a=1&fbclid=z") == url_key("https://x.example.com/a?a=1&b=2")


def test_cpp_csharp_and_c_are_different_jobs():
    assert len({title_key("C++ Developer Intern"), title_key("C# Developer Intern"),
                title_key("C Developer Intern"), title_key(".NET Developer Intern")}) == 4


def test_the_organizers_name_inside_the_title_doesnt_split_a_job():
    assert title_key("Software Engineer Intern - FPT Software", "FPT Software") == \
        title_key("Software Engineer Intern", "FPT Software")
    assert title_key("FPT Hackathon", "FPT") == "hackathon"


def test_the_deadline_is_part_of_the_dedupe_key_only():
    base, dedupe = keys(opp(deadline="2026-11-20"), "m1")
    assert dedupe == f"{base}|2026-11-20"
    assert keys(opp(), "m1")[1] == f"{base}|nodate"


def test_a_second_sighting_fills_gaps_and_keeps_the_better_relevance():
    first = opp(relevance=60, why="ok", url=None, kind="other")
    second = opp(relevance=80, why="great", url="https://x.example.com", deadline="2026-11-01",
                 mode="on_site", country="VN", organizer="Other name", kind="internship")
    merged = merge(first, second)
    assert (merged.relevance, merged.why, merged.url, merged.deadline) == (80, "great", "https://x.example.com",
                                                                          "2026-11-01")
    assert merged.kind == "internship"  # the kind goes with the clearer sighting's why
    assert (merged.organizer, merged.mode, merged.country) == ("Example Co", "on_site", "VN")  # only gaps are filled


# --- scoring ---------------------------------------------------------------------------------

def test_signed_weights_add_up():
    value, parts = score(opp(title="AI Sales Intern", relevance=50), PROFILE)
    assert value == 50 + 20 - 20 + 20
    assert explain(parts) == "relevance 50, +20 AI, +20 Internship, -20 Sales"


def test_keywords_match_whole_words_only():
    assert points(title="Salesforce Developer") == 50      # not "Sales"
    assert points(title="Retail Assistant") == 50          # "ai" inside a word is nothing
    assert points(title="Software Tester") == 40


def test_ai_in_capitals_is_ai_but_the_vietnamese_word_ai_is_not():
    assert points(title="Ai cũng có thể tham gia") == 50   # "anyone can join"
    assert points(title="Kỹ sư AI") == 70
    assert points(title="Kỹ sư trí tuệ nhân tạo") == 70    # an alias, matched without accents too


def test_aliases_count_once_per_keyword():
    assert points(title="Thực tập sinh / Intern Backend") == 70


def test_keywords_ignore_the_why_and_eligibility_text():
    assert points(why="Middle of the week, remote sensing", eligibility="Middle school AI fans") == 50
    assert points(title="Middle Backend Developer") == 55


HOME = dict(mode="on_site", country="VN", home="HCMC")
HANOI = dict(mode="on_site", country="VN")
ABROAD = dict(mode="on_site", country="AU")
REMOTE_ANY = dict(mode="remote")


@pytest.mark.parametrize("place, location, expected", [
    (HOME, "Thu Duc", 70),                   # home: the HCMC boost
    (HANOI, "Hanoi", 20),                    # elsewhere in VN: -30
    (HANOI, "Hanoi office, TP.HCM candidates welcome", 20),  # the word alone earns nothing
    (dict(mode="remote", country="VN"), None, 50),   # remote within your country is fine
    (REMOTE_ANY, None, 20),                  # worldwide remote is not, with home_countries
    (ABROAD, "Sydney", 20),
    (dict(mode="unknown"), None, 50),
])
def test_the_location_rule_comes_from_the_place_facts(place, location, expected):
    assert points(location=location, **place) == expected


def test_kinds_youre_not_open_to_sink():
    assert points(kind="other") == 0               # 50 - 50


def test_penalties_still_count_among_the_best_items():
    # Capped at 100, these three tied, and the HCMC one could come last
    at_home = points(title="AI Engineer Intern", relevance=85, **HOME)
    in_hanoi = points(title="AI Engineer Intern", relevance=85, **HANOI)
    other_kind = points(title="AI Engineer Intern", relevance=85, kind="other", **HOME)
    assert at_home == 145 and at_home > in_hanoi == 95 and at_home > other_kind == 95
    assert points(title="Sales Tester", relevance=5, **ABROAD) == -55


def test_a_boost_in_the_location_of_an_unwanted_place_doesnt_count():
    assert points(location="On-site in Hanoi", **HANOI) == 20      # not +10 On-site
    assert points(location="Remote (Singapore)", **REMOTE_ANY) == 20
    assert points(title="On-site Backend Developer", **HOME) == 80  # in the title it counts


def test_when_the_model_couldnt_tell_the_location_text_can_still_say_home():
    value, parts = score(opp(location="Quận 1, TP.HCM"), PROFILE)
    assert value == 70 and parts[-1] == ("at home (HCMC, from the location text)", 20)


def test_plurals_match_too():
    assert points(title="Summer Internships 2027") == 70
    assert points(title="AI Interns wanted") == 90


# --- location_weight: place facts judged against the current homes -------------------------

def weight(profile=None, **changes):
    from assistant.rank import location_weight
    return location_weight(opp(**changes), profile or HOMES)


HOMES = replace(PROFILE, homes=(Home("HCMC", "VN", 10), Home("Sydney", "AU", 5)), outside_home=-30,
                aliases={**PROFILE.aliases, "HCMC": ("Saigon",)})


def test_the_home_hint_picks_that_home():
    assert weight(mode="on_site", country="AU", home="Sydney") == ("at home (Sydney)", 5)


def test_a_stored_home_hint_matches_a_home_in_any_case():
    lower = replace(HOMES, homes=(Home("hcmc", "VN", 10),))
    assert weight(mode="on_site", country="AU", home="HCMC", profile=lower) == ("at home (hcmc)", 10)


def test_location_text_finds_a_home_only_when_the_mode_is_unknown():
    assert weight(mode="unknown", location="Saigon office") == ("at home (HCMC, from the location text)", 10)
    for mode in ("on_site", "hybrid"):
        assert weight(mode=mode, country="VN", location="Saigon office") == ("elsewhere in VN", -30)


def test_elsewhere_in_a_home_country_and_abroad():
    assert weight(mode="on_site", country="AU", location="Melbourne") == ("elsewhere in AU", -30)
    assert weight(mode="on_site", country="ZZ") == ("abroad", -30)
    assert weight(mode="hybrid", country="ZZ") == ("abroad", -30)


@pytest.mark.parametrize("ok, country, expected", [
    ("home_countries", "VN", None),
    ("home_countries", None, ("remote outside your home countries", -30)),
    ("anywhere", "ZZ", None),
    ("anywhere", None, None),
    ("no", "VN", ("remote", -30)),
])
def test_remote_is_judged_by_remote_ok(ok, country, expected):
    assert weight(replace(HOMES, remote_ok=ok), mode="remote", country=country) == expected


def test_a_remote_item_is_never_at_home():
    no_remote = replace(HOMES, remote_ok="no")
    assert weight(no_remote, mode="remote", country="VN", home="HCMC", location="HCMC") == ("remote", -30)


def test_unknown_mode_without_a_text_match_changes_nothing():
    assert weight(mode="unknown", country="AU", location="Somewhere") is None


def test_a_country_home_is_home_anywhere_in_the_country():
    profile = replace(HOMES, homes=(Home("Vietnam", "VN", 15, "country"),))
    assert weight(profile, mode="on_site", country="VN", location="Hanoi") == ("at home (Vietnam)", 15)


def test_a_region_home_matches_its_aliases_in_the_region_field():
    profile = replace(HOMES, homes=(Home("New South Wales", "AU", 5, "region"),),
                      aliases={"New South Wales": ("NSW",)})
    assert weight(profile, mode="on_site", country="AU", region="NSW") == ("at home (New South Wales)", 5)


def test_a_stale_home_hint_is_ignored():
    assert weight(mode="on_site", country="DE", home="Berlin") == ("abroad", -30)


def test_a_zero_outside_home_means_elsewhere_and_abroad_change_nothing():
    zero = replace(HOMES, outside_home=0)
    assert weight(zero, mode="on_site", country="AU") is None
    assert weight(zero, mode="on_site", country="ZZ") is None


def test_a_second_sighting_takes_all_four_place_facts_only_when_the_old_place_was_unknown():
    unknown = opp()
    on_site = opp(mode="on_site", country="VN", region="Ho Chi Minh", home="HCMC")
    got = merge(unknown, on_site)
    assert (got.mode, got.country, got.region, got.home) == ("on_site", "VN", "Ho Chi Minh", "HCMC")
    assert merge(on_site, opp(mode="remote", country=None)) == on_site
