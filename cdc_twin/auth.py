"""
User accounts for the dashboard (the login page).

* Accounts live in ``users.json`` next to the history database. A password is never stored, only a salted
  PBKDF2-SHA256 hash of it.
* Login is **off until the first account exists**: then the dashboard works exactly as before. The first account
  (an admin) can only be created from the server computer itself; after that every page and API call needs a login.
* Two roles: ``admin`` (also manages the accounts and the live-database settings) and ``user``.
* Every account has a session version ``sv``: changing its password or removing it ends its open sessions.
* Too many wrong passwords from one address (or for one name) lock further tries for a short while.

Forgotten admin password:  python scripts/users.py reset-password <name>   (on the server computer)
"""
from __future__ import annotations
import hashlib, hmac, json, os, pathlib, re, secrets, threading, time

ITERATIONS = 240_000
ROLES = ("admin", "user")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{1,39}$")
MIN_PASSWORD = 8
MAX_FAILS, LOCK_SECONDS = 5, 60


class AuthError(Exception):
    """A message that can be shown to the person as it is."""


def hash_password(pw: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        algo, it, salt, dk = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), dk)


_DUMMY = hash_password("not-a-real-password", b"\0" * 16)   # same work for an unknown name (no timing hint)


def secret_key(path: pathlib.Path) -> bytes:
    """The key that signs the session cookie. Made once, kept next to users.json (never inside the project code)."""
    path = pathlib.Path(path)
    try:
        key = path.read_bytes()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_bytes(48)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key)
    return key


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME_RE.match(name):
        raise AuthError("A username has 2 to 40 letters, digits or . _ @ - and starts with a letter or digit.")
    return name


def check_new_password(pw: str, name: str = "") -> str:
    pw = pw or ""
    if len(pw) < MIN_PASSWORD:
        raise AuthError(f"The password needs at least {MIN_PASSWORD} characters.")
    if len(pw) > 200:
        raise AuthError("The password is too long.")
    if name and pw.strip().lower() == name.strip().lower():
        raise AuthError("The password must not be the same as the username.")
    return pw


class Users:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.lock = threading.RLock()
        self._cache: tuple[float, dict] | None = None
        self.fails: dict[str, list] = {}          # key -> [count, locked_until]

    # ----------------------------------------------------------------- storage
    def _load(self) -> dict:
        try:
            m = self.path.stat().st_mtime
        except FileNotFoundError:
            return {"users": {}}
        if self._cache and self._cache[0] == m:
            return self._cache[1]
        data = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        data.setdefault("users", {})
        self._cache = (m, data)
        return data

    def _save(self, data: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self._cache = None

    @staticmethod
    def _public(u: dict) -> dict:
        return {k: u.get(k) for k in ("name", "display", "role", "created", "last_login")}

    # ----------------------------------------------------------------- reading
    def enabled(self) -> bool:
        with self.lock:
            return bool(self._load()["users"])

    def get(self, name: str) -> dict | None:
        with self.lock:
            return self._load()["users"].get((name or "").strip().lower())

    def list(self) -> list[dict]:
        with self.lock:
            us = self._load()["users"].values()
            return sorted((self._public(u) for u in us), key=lambda u: (u["role"] != "admin", u["name"].lower()))

    def session_ok(self, name: str, sv) -> dict | None:
        u = self.get(name)
        return u if u and u.get("sv") == sv else None

    # ----------------------------------------------------------------- changes
    def add(self, name: str, password: str, role: str = "user", display: str = "") -> dict:
        name = check_name(name)
        check_new_password(password, name)
        if role not in ROLES:
            raise AuthError("Unknown role.")
        with self.lock:
            data = self._load()
            key = name.lower()
            if key in data["users"]:
                raise AuthError(f"There is already an account called {name}.")
            data = json.loads(json.dumps(data))
            data["users"][key] = {"name": name, "display": (display or "").strip()[:60] or name, "role": role,
                                  "hash": hash_password(password), "sv": secrets.token_hex(8),
                                  "created": time.strftime("%Y-%m-%d %H:%M:%S"), "last_login": None}
            self._save(data)
            return self._public(data["users"][key])

    def _admins(self, data) -> list[str]:
        return [k for k, u in data["users"].items() if u.get("role") == "admin"]

    def update(self, name: str, password: str | None = None, role: str | None = None, display: str | None = None) -> dict:
        with self.lock:
            data = json.loads(json.dumps(self._load()))
            key = (name or "").strip().lower()
            u = data["users"].get(key)
            if not u:
                raise AuthError("No such account.")
            if role is not None:
                if role not in ROLES:
                    raise AuthError("Unknown role.")
                if u["role"] == "admin" and role != "admin" and self._admins(data) == [key]:
                    raise AuthError("This is the only admin. Make another account admin first.")
                u["role"] = role
            if display is not None:
                u["display"] = display.strip()[:60] or u["name"]
            if password is not None:
                u["hash"] = hash_password(check_new_password(password, u["name"]))
                u["sv"] = secrets.token_hex(8)          # every open session of this account ends
            self._save(data)
            return self._public(u)

    def remove(self, name: str):
        with self.lock:
            data = json.loads(json.dumps(self._load()))
            key = (name or "").strip().lower()
            if key not in data["users"]:
                raise AuthError("No such account.")
            if data["users"][key].get("role") == "admin" and self._admins(data) == [key]:
                raise AuthError("This is the only admin and cannot be removed.")
            del data["users"][key]
            self._save(data)

    # ----------------------------------------------------------------- login
    def _locked(self, keys) -> int:
        now = time.time()
        return max([int(self.fails[k][1] - now) + 1 for k in keys if k in self.fails and self.fails[k][1] > now] or [0])

    def verify(self, name: str, password: str, client: str = "") -> dict:
        keys = [f"ip:{client}", f"name:{(name or '').strip().lower()}"]
        with self.lock:
            wait = self._locked(keys)
            if wait:
                raise AuthError(f"Too many wrong tries. Wait {wait} seconds and try again.")
        u = self.get(name)
        ok = check_password(password or "", u["hash"]) if u else (check_password(password or "", _DUMMY) and False)
        with self.lock:
            if not ok:
                for k in keys:
                    c = self.fails.setdefault(k, [0, 0])
                    c[0] += 1
                    if c[0] >= MAX_FAILS:
                        c[0], c[1] = 0, time.time() + LOCK_SECONDS
                raise AuthError("Wrong username or password.")
            for k in keys:
                self.fails.pop(k, None)
            data = json.loads(json.dumps(self._load()))
            data["users"][u["name"].lower()]["last_login"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self._save(data)
            return data["users"][u["name"].lower()]
