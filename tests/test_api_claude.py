from api_helpers import PASSWORD, api, bearer  # noqa: F401

from assistant.engine import api_claude


def test_a_report_is_delivered_by_presence(api, monkeypatch):
    sent = []
    monkeypatch.setattr(api_claude, "deliver", lambda db, bus, **kw: sent.append(kw) or ["telegram"])
    _, key = api.pair("laptop")
    message = "Added the toggle <b>.\nDetails follow." + "x" * 3000
    r = api.client.post("/api/claude/report", json={"project": "pocket-assistant", "message": message},
                        headers=bearer(key))
    assert r.status_code == 200
    kw = sent[0]
    assert kw["pc_line"] == "Claude finished in pocket-assistant: Added the toggle <b>."
    assert "&lt;b&gt;" in kw["telegram_html"] and len(kw["telegram_html"]) < 1700 and kw["urgent"] is False


def test_only_a_paired_machine_reports_and_size_is_limited(api):
    assert api.client.post("/api/claude/report", json={"project": "p", "message": "m"},
                           headers=bearer(PASSWORD)).status_code == 403
    _, key = api.pair("laptop")
    assert api.client.post("/api/claude/report", json={"project": "p", "message": "m" * 8001},
                           headers=bearer(key)).status_code == 422
