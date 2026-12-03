import json

import pytest

from assistant import costs
from assistant.commands import SYSTEM_PROMPT, TOOLS, command_request, parse_command

VALID = {
    "play": {"query": "Để Ai Cần", "platform": "youtube"},
    "open_website": {"url": "https://example.com"},
    "search": {"query": "tauri", "platform": "google"},
    "open_app": {"name": "notepad"},
    "open_folder": {"folder": "Downloads"},
    "find_file": {"query": "cv"},
    "media": {"action": "mute"},
    "arrange_windows": {"left": "code", "right": "chrome"},
    "close_app": {"name": "notepad"},
    "claude_code": {"project": "pocket-assistant", "prompt": "Add a dark mode toggle to Settings."},
}


def reply(tool, args=None, **extra):
    return json.dumps({"tool": tool, "args": args or {}, "say": "ok", **extra})


def test_table_has_nine_tools():
    assert set(TOOLS) == set(VALID)


@pytest.mark.parametrize("tool", VALID)
def test_valid_args_round_trip_with_table_tier(tool):
    p = parse_command(reply(tool, VALID[tool]))
    assert (p.tool, p.args, p.tier) == (tool, VALID[tool], TOOLS[tool].tier)


def test_tier_comes_from_table_not_reply():
    assert parse_command(reply("close_app", {"name": "x"}, tier="harmless")).tier == "change"


@pytest.mark.parametrize("bad", [
    reply("format_disk", {}),
    reply("open_app", {"name": "x", "extra": 1}),
    reply("open_website", {"url": "javascript:alert(1)"}),
    reply("open_website", {"url": "file:///c:/x"}),
    reply("search", {"query": "a" * 201}),
    reply("search", {"query": "x", "platform": "translate", "to": "xx-yy"}),
    reply("search", {"query": "x", "platform": "translate", "to": "english"}),
    reply("open_app", {"name": "a" * 101}),
    reply("arrange_windows", {"left": "a" * 101, "right": "b"}),
    reply("arrange_windows", {}),
    reply("arrange_windows", {"left": "a"}),
    reply("arrange_windows", {"left": "a", "right": "b", "minimise_all": True}),
    reply("media", {"action": "explode"}),
    "not json",
])
def test_invalid_replies_raise(bad):
    with pytest.raises(ValueError):
        parse_command(bad)


def test_bare_domain_gets_https():
    assert parse_command(reply("open_website", {"url": "example.com"})).args == {"url": "https://example.com"}
    assert parse_command(reply("open_website", {"url": "example.com:8080/x"})).args["url"] == "https://example.com:8080/x"


def test_minimise_all_and_null_tool():
    assert parse_command(reply("arrange_windows", {"minimise_all": True})).args == {"minimise_all": True}
    p = parse_command(json.dumps({"tool": None, "args": {}, "say": "no tool fits"}))
    assert (p.tool, p.tier, p.say) == (None, None, "no tool fits")


def test_say_is_shortened():
    p = parse_command(json.dumps({"tool": None, "args": {}, "say": "x" * 300}))
    assert len(p.say) == 160


def test_request_shape():
    r = command_request("open notepad", "claude-haiku-5-5")
    assert (r.purpose, r.max_tokens, r.timeout_s) == ("command", 1200, 10)  # room for a rewritten prompt
    assert r.system == SYSTEM_PROMPT == command_request("other", "claude-haiku-5-5").system
    assert r.messages == [{"role": "user", "content": "open notepad"}]
    assert r.output_schema


def test_text_over_500_raises():
    with pytest.raises(ValueError):
        command_request("a" * 501, "claude-haiku-5-5")


def test_command_not_essential():
    assert costs.is_essential("command") is False


def test_schema_args_lists_every_field():
    from assistant.commands import _schema
    schema = _schema()
    args = schema["properties"]["args"]
    props = (schema["$defs"][args["$ref"].split("/")[-1]] if "$ref" in args else args)["properties"]
    assert set(props) == {"query", "url", "name", "folder", "action", "left", "right", "minimise_all", "platform", "to",
                          "project", "prompt"}


def test_nulls_for_unused_fields_parse():
    nulls = dict.fromkeys(["query", "url", "name", "folder", "action", "left", "right", "minimise_all",
                           "platform", "to", "project", "prompt"])
    p = parse_command(reply("play", {**nulls, "query": "lofi"}))
    assert (p.tool, p.args, p.tier) == ("play", {"query": "lofi", "platform": "youtube"}, "harmless")


def test_default_platform_is_always_filled_in():
    assert parse_command(reply("play", {"query": "Skyfall"})).args == {"query": "Skyfall", "platform": "youtube"}
    assert parse_command(reply("search", {"query": "x"})).args == {"query": "x", "platform": "google"}


def test_platform_names_ignore_capitals():
    assert parse_command(reply("play", {"query": "x", "platform": "Spotify"})).args["platform"] == "spotify"
    assert parse_command(reply("search", {"query": "x", "platform": "GitHub"})).args["platform"] == "github"


def test_translate_gets_a_language_and_others_drop_it():
    args = parse_command(reply("search", {"query": "hello", "platform": "translate"})).args
    assert args == {"query": "hello", "platform": "translate", "to": "en"}
    assert parse_command(reply("search", {"query": "x", "platform": "translate", "to": "pt-BR"})).args["to"] == "pt-BR"
    assert "to" not in parse_command(reply("search", {"query": "x", "platform": "maps", "to": "vi"})).args


@pytest.mark.parametrize("tool,platform", [("play", "tiktok"), ("play", "maps"), ("search", "spotify")])
def test_a_platform_not_allowed_is_a_refusal_naming_the_known_ones(tool, platform):
    # a refusal, not an unusable answer: that would send the bar to its offline patterns and their default
    p = parse_command(reply(tool, {"query": "x", "platform": platform}))
    assert (p.tool, p.tier) == (None, None)
    assert platform in p.say and ("youtube, spotify" in p.say if tool == "play" else "google" in p.say)


def test_prompt_lists_platforms_and_defaults():
    for name in ("spotify", "maps", "translate", "shopee", "wikipedia", "github"):
        assert name in SYSTEM_PROMPT
    assert "play_youtube" not in SYSTEM_PROMPT and "web_search" not in SYSTEM_PROMPT


def test_prompt_keeps_title_by_artist_and_version_words():
    assert "TITLE by ARTIST" in SYSTEM_PROMPT and "nightcore" in SYSTEM_PROMPT and "playlist" in SYSTEM_PROMPT



def test_claude_code_is_a_change_and_checks_its_prompt():
    p = parse_command(reply("claude_code", {"project": "pocket-assistant", "prompt": "Line one.\nLine two.\tok"}))
    assert p.tier == "change" and p.args["prompt"] == "Line one.\nLine two.\tok"
    for bad in ({"project": "x", "prompt": "a" * 4001}, {"project": "x", "prompt": "bell\x07"},
                {"project": r"C:\Users\x", "prompt": "do it"}, {"project": "x", "prompt": ""}):
        with pytest.raises(ValueError):
            parse_command(reply("claude_code", bad))


def test_the_prompt_lists_the_projects_it_was_given():
    r = command_request("claude: fix it", "claude-haiku-5-5", projects=["pocket-assistant", "thesis"])
    assert "pocket-assistant" in r.system and "thesis" in r.system
    assert "claude_code" in SYSTEM_PROMPT



def test_claude_code_takes_a_project_or_a_folder_never_both():
    p = parse_command(reply("claude_code", {"folder": r"C:\Users\me\Downloads\old repo", "prompt": "Fix the build."}))
    assert p.args == {"folder": r"C:\Users\me\Downloads\old repo", "prompt": "Fix the build."}
    for bad in ({"prompt": "x"}, {"project": "p", "folder": r"C:\x", "prompt": "x"},
                {"folder": "x" * 261, "prompt": "x"}):
        with pytest.raises(ValueError):
            parse_command(reply("claude_code", bad))
