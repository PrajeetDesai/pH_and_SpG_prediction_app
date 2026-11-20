"""
Accounts of the dashboard login, from the server computer (for example when the admin password is forgotten).

    python scripts/users.py list
    python scripts/users.py add <name> [--admin] [--display "Full name"]
    python scripts/users.py reset-password <name>
    python scripts/users.py make-admin <name>
    python scripts/users.py remove <name>
    python scripts/users.py off            # remove ALL accounts: the dashboard is open again, without a login

The accounts are in data/users.json (next to the history database; use --db for another one). Passwords are typed in
hidden and only their hash is saved. A changed password ends the open sessions of that account.
"""
from __future__ import annotations
import argparse, getpass, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cdc_twin import auth   # noqa: E402


def ask_password(name: str) -> str:
    while True:
        pw = getpass.getpass(f"New password for {name}: ")
        try:
            auth.check_new_password(pw, name)
        except auth.AuthError as ex:
            print(" ", ex)
            continue
        if getpass.getpass("Type it again: ") == pw:
            return pw
        print("  The two passwords are not the same.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "add", "reset-password", "make-admin", "remove", "off"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--admin", action="store_true")
    ap.add_argument("--display", default="")
    ap.add_argument("--db", default=str(ROOT / "data" / "history.db"), help="the history database the dashboard uses")
    a = ap.parse_args()
    path = pathlib.Path(a.db).with_name("users.json")
    U = auth.Users(path)
    try:
        if a.action == "list":
            us = U.list()
            print("Login is off (no account)." if not us else "\n".join(f"  {u['name']:24} {u['role']:6} last login {u['last_login'] or '-'}" for u in us))
            return
        if a.action == "off":
            if path.exists() and input(f"Remove ALL {len(U.list())} accounts and switch the login off? Type YES: ") == "YES":
                path.unlink(); print("Login is off. The dashboard opens without a login.")
            return
        if not a.name:
            ap.error("a name is needed")
        if a.action == "add":
            U.add(a.name, ask_password(a.name), "admin" if a.admin or not U.enabled() else "user", a.display)
            print(f"Account {a.name} made.")
        elif a.action == "reset-password":
            if not U.get(a.name):
                raise auth.AuthError("No such account.")
            U.update(a.name, password=ask_password(a.name)); print("Password changed.")
        elif a.action == "make-admin":
            U.update(a.name, role="admin"); print(f"{a.name} is now an admin.")
        elif a.action == "remove":
            U.remove(a.name); print(f"Account {a.name} removed.")
    except auth.AuthError as ex:
        print("Error:", ex); sys.exit(1)


if __name__ == "__main__":
    main()
