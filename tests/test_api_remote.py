from api_helpers import PASSWORD, api, bearer  # noqa: F401


def test_a_device_turns_its_remote_mode_on_and_off(api):
    did, key = api.pair("laptop")
    r = api.client.post("/api/remote", json={"on": True}, headers=bearer(key))
    assert r.status_code == 200 and r.json() == {"device_id": did}
    assert api.store.conn.execute("SELECT remote_on FROM devices WHERE id = ?", (did,)).fetchone()[0] == 1
    api.client.post("/api/remote", json={"on": False}, headers=bearer(key))
    assert api.store.conn.execute("SELECT remote_on FROM devices WHERE id = ?", (did,)).fetchone()[0] == 0


def test_the_owner_login_is_not_a_device(api):
    assert api.client.post("/api/remote", json={"on": True}, headers=bearer(PASSWORD)).status_code == 403


def test_history_shows_where_a_command_came_from(api):
    did, _ = api.pair("laptop")
    api.store.add_command(device_id=did, text="x", tool=None, args={}, tier=None, status="none", source="telegram")
    assert api.get("/api/commands")[0]["source"] == "telegram"
