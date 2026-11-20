"""Login tests: accounts file, the first admin, the login guard, roles, sessions ending, lock-out (pytest -q tests/)."""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "app"))
from cdc_twin import auth   # noqa: E402

J = {"Content-Type": "application/json"}


def post(c, url, body=None, **kw):
    return c.post(url, data=json.dumps(body or {}), headers=J, **kw)


def test_password_hash_and_accounts_file(tmp_path):
    h = auth.hash_password("correct horse")
    assert auth.check_password("correct horse", h) and not auth.check_password("wrong horse", h)
    U = auth.Users(tmp_path / "users.json")
    assert not U.enabled()
    U.add("Admin", "secret-pass-1", "admin")
    assert U.enabled() and U.get("admin")["name"] == "Admin"
    raw = (tmp_path / "users.json").read_text()
    assert "secret-pass-1" not in raw and "pbkdf2_sha256$" in raw          # only the hash is stored
    for bad in [("x", "longenough1"), ("ok-name", "short"), ("same-name", "same-name")]:
        try:
            U.add(*bad); assert False, bad
        except auth.AuthError:
            pass
    try:
        U.remove("admin"); assert False
    except auth.AuthError:                                                  # the only admin stays
        pass


def test_login_flow_roles_and_sessions(tmp_path):
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h.db", seed=False)
    a = app.test_client()
    # no account yet: open as before, and the first account can be made here only from this computer
    me = a.get("/api/auth/me").get_json()
    assert me["enabled"] is False and me["can_setup"] is True
    assert a.get("/api/history").status_code == 200
    r = post(a, "/api/auth/setup", {"name": "admin", "password": "admin-pass-1"}, environ_base={"REMOTE_ADDR": "10.1.2.3"})
    assert r.status_code == 403
    r = post(a, "/api/auth/setup", {"name": "admin", "password": "admin-pass-1", "display": "Plant Admin"})
    assert r.status_code == 200 and r.get_json()["user"]["role"] == "admin"
    assert post(a, "/api/auth/setup", {"name": "x2", "password": "another-pass"}).status_code == 400   # only once
    assert a.get("/api/history").status_code == 200                          # the admin is logged in now

    # somebody else: everything except the login itself is closed
    b = app.test_client()
    r = b.get("/api/history"); assert r.status_code == 401 and r.get_json()["login"] is True
    assert b.get("/api/knowledge").status_code == 401 and b.get("/").status_code == 200
    assert post(b, "/api/auth/login", {"name": "admin", "password": "nope-nope"}).status_code == 401
    # another web site may not post with the cookie
    assert b.post("/api/auth/login", data=json.dumps({"name": "admin", "password": "admin-pass-1"}), headers={**J, "Origin": "http://evil.example"}).status_code == 403

    # the admin adds a user; a user cannot manage accounts or delete batches
    assert post(a, "/api/auth/users", {"name": "ravi", "password": "ravi-pass-1"}).status_code == 200
    assert post(b, "/api/auth/login", {"name": "Ravi", "password": "ravi-pass-1"}).status_code == 200   # name is not case-sensitive
    assert b.get("/api/history").status_code == 200
    assert b.get("/api/auth/users").status_code == 403
    assert b.delete("/api/history/none").status_code == 403
    assert b.get("/api/auth/me").get_json()["user"]["name"] == "ravi"

    # a new password for ravi ends ravi's open session
    assert post(a, "/api/auth/users/ravi", {"password": "ravi-pass-2"}).status_code == 200
    assert b.get("/api/history").status_code == 401
    assert post(b, "/api/auth/login", {"name": "ravi", "password": "ravi-pass-2"}).status_code == 200
    # own password: the old one must be right; this browser stays logged in
    assert post(b, "/api/auth/password", {"old": "wrong", "new": "ravi-pass-3"}).status_code == 400
    assert post(b, "/api/auth/password", {"old": "ravi-pass-2", "new": "ravi-pass-3"}).status_code == 200
    assert b.get("/api/history").status_code == 200
    # the only admin cannot be removed or made a user; removing ravi ends ravi's session
    assert a.delete("/api/auth/users/admin", headers=J).status_code == 400
    assert post(a, "/api/auth/users/admin", {"role": "user"}).status_code == 400
    assert a.delete("/api/auth/users/ravi", headers=J).status_code == 200
    assert b.get("/api/history").status_code == 401
    # log out
    assert post(a, "/api/auth/logout").status_code == 200 and a.get("/api/history").status_code == 401


def test_too_many_wrong_passwords_lock(tmp_path):
    import server
    app = server.create_app(ROOT / "models", tmp_path / "h.db", seed=False)
    c = app.test_client()
    post(c, "/api/auth/setup", {"name": "admin", "password": "admin-pass-1"}); post(c, "/api/auth/logout")
    for _ in range(auth.MAX_FAILS):
        assert post(c, "/api/auth/login", {"name": "admin", "password": "wrong-pass"}).status_code == 401
    r = post(c, "/api/auth/login", {"name": "admin", "password": "admin-pass-1"})   # even the right one waits now
    assert r.status_code == 401 and "Wait" in r.get_json()["error"]
