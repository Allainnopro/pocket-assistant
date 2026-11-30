"""Backups for the keeper device, and profile.toml edited over the API.

Run: pytest
"""

import hashlib
import threading
from datetime import date

from api_helpers import PASSWORD, Api, bearer

from assistant.engine import api_admin
from assistant.engine.backup import backup_folder, make_backup
from assistant.models import OPPORTUNITY_KINDS

ORIGIN = {"Origin": "http://tauri.localhost"}


def make_api(tmp_path, keeper=False):
    """(api, device key); the paired device is the keeper when asked."""
    api = Api(tmp_path, "[backup]\nkeeper_device = 1\n" if keeper else "")
    return api, api.pair()[1]


def test_only_the_keeper_gets_the_backup(tmp_path):
    api, key = make_api(tmp_path, keeper=True)
    other = api.pair("phone")[1]
    path = make_backup(api.cfg.db_path, backup_folder(api.cfg), date(2026, 11, 27))
    r = api.client.get("/api/backup/latest", headers=bearer(key))
    assert r.status_code == 200 and r.headers["content-type"] == "application/gzip"
    assert r.content == path.read_bytes()
    assert r.headers["X-Backup-SHA256"] == hashlib.sha256(r.content).hexdigest()
    assert r.headers["X-Backup-Date"] == "2026-11-27"
    assert api.client.get("/api/backup/latest", headers=bearer(other)).status_code == 403
    assert api.client.get("/api/backup/latest", headers=bearer(PASSWORD)).status_code == 403
    api.close()


def test_no_keeper_set_means_nobody_gets_it(tmp_path):
    api, key = make_api(tmp_path)
    make_backup(api.cfg.db_path, backup_folder(api.cfg), date(2026, 11, 27))
    assert api.client.get("/api/backup/latest", headers=bearer(key)).status_code == 403
    api.close()


def test_no_backup_yet_is_404(tmp_path):
    api, key = make_api(tmp_path, keeper=True)
    assert api.client.get("/api/backup/latest", headers=bearer(key)).status_code == 404
    api.close()


def test_backup_headers_are_readable_from_the_app(tmp_path):
    api, key = make_api(tmp_path, keeper=True)
    make_backup(api.cfg.db_path, backup_folder(api.cfg), date(2026, 11, 27))
    r = api.client.get("/api/backup/latest", headers={**bearer(key), **ORIGIN})
    exposed = r.headers["access-control-expose-headers"]
    assert "X-Backup-Date" in exposed and "X-Backup-SHA256" in exposed
    api.close()


def test_profile_round_trip_sends_profile_changed(tmp_path):
    api, key = make_api(tmp_path)
    events = api.bus.subscribe()
    text = '[me]\nopen_to = ["internship"]\n'
    r = api.client.put("/api/profile/text", json={"text": text}, headers=bearer(key))
    assert r.status_code == 200 and r.json() == {"text": text}
    assert api.cfg.profile_path.read_bytes().decode() == text
    assert events.get_nowait()["kind"] == "profile_changed"
    assert api.client.get("/api/profile/text", headers=bearer(key)).json() == {"text": text}
    api.close()


def test_a_broken_profile_is_refused_and_the_old_one_kept(tmp_path):
    api, key = make_api(tmp_path)
    before = api.cfg.profile_path.read_bytes()
    events = api.bus.subscribe()
    r = api.client.put("/api/profile/text", json={"text": "interests = ["}, headers=bearer(key))
    assert r.status_code == 400 and r.json()["detail"]
    assert "profile.toml.new" not in r.json()["detail"]
    assert api.cfg.profile_path.read_bytes() == before
    assert not (tmp_path / "profile.toml.new").exists()
    assert events.empty()
    api.close()


def test_a_profile_over_64_kb_is_refused(tmp_path):
    api, key = make_api(tmp_path)
    before = api.cfg.profile_path.read_bytes()
    r = api.client.put("/api/profile/text", json={"text": "#" * 65_537}, headers=bearer(key))
    assert r.status_code == 413
    assert api.cfg.profile_path.read_bytes() == before
    api.close()


def test_the_limit_counts_bytes_not_characters(tmp_path):
    api, key = make_api(tmp_path)
    text = "#" + "đ" * 32_768  # 32,769 characters, 65,537 bytes
    r = api.client.put("/api/profile/text", json={"text": text}, headers=bearer(key))
    assert r.status_code == 413
    api.close()


def test_other_paths_keep_the_small_body_limit(tmp_path):
    api, key = make_api(tmp_path)
    r = api.client.post("/api/pair", json={"code": "x", "device_name": "y" * 5000})
    assert r.status_code == 413
    api.close()


def test_put_passes_the_cors_preflight(tmp_path):
    api, _ = make_api(tmp_path)
    r = api.client.options("/api/profile/text", headers={**ORIGIN, "Access-Control-Request-Method": "PUT",
                                                         "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200 and "PUT" in r.headers["access-control-allow-methods"]
    api.close()


def test_a_profile_that_is_not_utf8_is_a_clear_error_on_read(tmp_path):
    api, key = make_api(tmp_path)
    api.cfg.profile_path.write_bytes(bytes([0xFF, 0xFE]) + b"[me]")
    r = api.client.get("/api/profile/text", headers=bearer(key))
    assert r.status_code == 422 and "UTF-8" in r.json()["detail"]
    api.close()


def test_two_puts_at_once_cannot_install_an_unvalidated_text(tmp_path, monkeypatch):
    api, key = make_api(tmp_path)
    good = "[me]" + chr(10) + 'open_to = ["internship"]' + chr(10)
    entered, release, first = threading.Event(), threading.Event(), []
    real = api_admin.load_profile

    def held(path):
        result = real(path)  # a good text passes; then the first caller waits before replacing
        if not first:
            first.append(1)
            entered.set()
            assert release.wait(10)
        return result

    monkeypatch.setattr(api_admin, "load_profile", held)
    out = {}

    def put(name, text):
        out[name] = api.client.put("/api/profile/text", json={"text": text}, headers=bearer(key))

    a = threading.Thread(target=put, args=("a", good))
    a.start()
    assert entered.wait(10)
    b = threading.Thread(target=put, args=("b", "interests = ["))
    b.start()
    b.join(1)  # without the lock B would finish here and delete the file A is about to move
    release.set()
    a.join(10)
    b.join(10)
    assert out["a"].status_code == 200 and out["b"].status_code == 400
    assert api.cfg.profile_path.read_bytes().decode() == good
    api.close()


def form_of(api, key):
    form = api.client.get("/api/profile", headers=bearer(key)).json()
    form.pop("all_kinds")
    return form


def test_get_profile_returns_the_form_and_all_kinds(tmp_path):
    api, key = make_api(tmp_path)
    r = api.client.get("/api/profile", headers=bearer(key))
    assert r.status_code == 200
    assert r.json()["levels"] == ["student"] and r.json()["all_kinds"] == list(OPPORTUNITY_KINDS)
    api.close()


def test_put_profile_saves_and_sends_profile_changed(tmp_path):
    api, key = make_api(tmp_path)
    events = api.bus.subscribe()
    form = form_of(api, key)
    form["levels"] = ["intern"]
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 200 and r.json()["levels"] == ["intern"] and r.json()["all_kinds"]
    assert 'levels = ["intern"]' in api.cfg.profile_path.read_text(encoding="utf-8")
    assert events.get_nowait()["kind"] == "profile_changed"
    api.close()


def test_put_profile_with_a_word_in_both_lists_is_refused(tmp_path):
    api, key = make_api(tmp_path)
    before = api.cfg.profile_path.read_bytes()
    form = form_of(api, key)
    form["keywords"] = [{"word": "AI", "weight": 15}, {"word": "AI", "weight": -5}]
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 400 and "AI is listed twice" in r.json()["detail"]
    assert api.cfg.profile_path.read_bytes() == before
    api.close()


def test_duplicate_words_are_found_ignoring_case(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["keywords"] = [{"word": "AI", "weight": 15}, {"word": "ai", "weight": -5}]
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 400 and "ai is listed twice" in r.json()["detail"]
    api.close()


def test_put_profile_with_a_bad_shape_is_422(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["keywords"] = [{"word": "AI", "weight": "lots"}]
    assert api.client.put("/api/profile", json=form, headers=bearer(key)).status_code == 422
    form["keywords"] = [{"word": "AI", "weight": 0}]
    assert api.client.put("/api/profile", json=form, headers=bearer(key)).status_code == 422
    api.close()


def test_put_profile_with_an_unknown_kind_is_400(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["open_to"] = ["party"]
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 400 and "party" in r.json()["detail"]
    api.close()


def test_put_profile_over_the_size_limit_is_413(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["interests"] = ["x" * 70_000]
    assert api.client.put("/api/profile", json=form, headers=bearer(key)).status_code == 413
    api.close()


def test_get_profile_on_a_broken_file_is_422(tmp_path):
    api, key = make_api(tmp_path)
    api.cfg.profile_path.write_text("level = [", encoding="utf-8")
    r = api.client.get("/api/profile", headers=bearer(key))
    assert r.status_code == 422 and "not valid TOML" in r.json()["detail"]
    api.close()


def test_a_padded_home_keeps_its_aliases(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["homes"] = [{"name": " HCMC ", "country": "VN", "weight": 10, "area": "city"}]
    form["aliases"] = {"HCMC": ["Sài Gòn"]}
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 200 and r.json()["homes"][0]["name"] == "HCMC" and r.json()["aliases"] == {"HCMC": ["Sài Gòn"]}
    api.close()


def test_text_and_form_saves_share_the_lock(tmp_path, monkeypatch):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    entered, release, first = threading.Event(), threading.Event(), []
    real = api_admin.load_profile

    def held(path):
        result = real(path)
        if not first:
            first.append(1)
            entered.set()
            assert release.wait(10)
        return result

    monkeypatch.setattr(api_admin, "load_profile", held)
    out = {}

    def put_form():
        out["a"] = api.client.put("/api/profile", json=form, headers=bearer(key))

    def put_text():
        out["b"] = api.client.put("/api/profile/text", json={"text": "interests = ["}, headers=bearer(key))

    a = threading.Thread(target=put_form)
    a.start()
    assert entered.wait(10)
    b = threading.Thread(target=put_text)
    b.start()
    b.join(1)
    release.set()
    a.join(10)
    b.join(10)
    assert out["a"].status_code == 200 and out["b"].status_code == 400
    assert api.cfg.profile_path.read_text(encoding="utf-8").startswith("[me]")
    api.close()


def test_put_profile_strips_alias_keys_like_home(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["homes"] = [{"name": " HCMC ", "country": "VN", "weight": 10, "area": "city"}]
    form["aliases"] = {"HCMC ": ["Saigon"], "  ": ["nobody"]}
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 200
    assert r.json()["aliases"] == {"HCMC": ["Saigon"]}
    api.close()


def test_put_profile_with_the_old_level_and_home_keys_is_422(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    old = {k: v for k, v in form.items() if k not in ("levels", "homes")}
    old["level"], old["home"] = "student", "Hanoi"
    assert api.client.put("/api/profile", json=old, headers=bearer(key)).status_code == 422
    api.close()


def test_two_homes_round_trip_in_order(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    homes = [{"name": "Sydney", "country": "AU", "weight": 20, "area": "city"},
             {"name": "Hanoi", "country": "VN", "weight": 10, "area": "region"}]
    form["homes"] = homes
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 200 and r.json()["homes"] == homes
    assert api.cfg.profile_path.read_text(encoding="utf-8").count("[[location.homes]]") == 2
    assert api.client.get("/api/profile", headers=bearer(key)).json()["homes"] == homes
    api.close()


def test_a_padded_alias_key_merges_into_its_home(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["homes"] = [{"name": " Sydney ", "country": "AU", "weight": 20, "area": "city"}]
    form["aliases"] = {" Sydney ": ["SYD"], "Sydney": ["Sydney NSW"]}
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 200 and r.json()["aliases"] == {"Sydney": ["SYD", "Sydney NSW"]}
    api.close()


def test_a_home_that_is_also_a_keyword_is_400(tmp_path):
    api, key = make_api(tmp_path)
    form = form_of(api, key)
    form["homes"] = [{"name": "Hanoi", "country": "VN", "weight": 10, "area": "city"}]
    form["keywords"] = [{"word": "hanoi", "weight": 5}]
    r = api.client.put("/api/profile", json=form, headers=bearer(key))
    assert r.status_code == 400 and "are homes and also in" in r.json()["detail"]
    api.close()


def test_get_profile_converts_an_old_shape_file(tmp_path):
    api, key = make_api(tmp_path)
    api.cfg.profile_path.write_text('[me]\nlevel = "intern"\n[location]\nhome = "Hanoi"\n[boost]\nHanoi = 10\n',
                                    encoding="utf-8")
    body = api.client.get("/api/profile", headers=bearer(key)).json()
    assert body["levels"] == ["intern"] and [h["name"] for h in body["homes"]] == ["Hanoi"]
    assert body["homes"][0]["weight"] == 10 and "home" not in body and "level" not in body
    api.close()
