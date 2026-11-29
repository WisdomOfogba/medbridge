"""Access: sign-in, roles and facility limits. The server checks role and facility on every call (NFR-01)."""
import hashlib
import hmac
import os
from dataclasses import dataclass


class AccessDenied(Exception):
    pass


@dataclass(frozen=True)
class User:
    id: int
    username: str
    full_name: str
    role: str
    facility_id: int | None


def hash_password(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return salt.hex() + "$" + h.hex()


def verify_password(pw: str, stored: str) -> bool:
    salt_hex, h_hex = stored.split("$")
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), 200_000)
    return hmac.compare_digest(h.hex(), h_hex)


def _user(row) -> User:
    return User(row["id"], row["username"], row["full_name"], row["role"], row["facility_id"])


def sign_in(conn, username: str, password: str) -> User | None:
    r = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if r and verify_password(password, r["password_hash"]):
        return _user(r)
    return None


def get_user(conn, user_id: int) -> User:
    return _user(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


STAFF_ROLES = {"pharmacist", "waste_officer"}


def require(user: User, roles: set[str], facility_id: int | None = None) -> None:
    if user.role not in roles:
        raise AccessDenied(f"Role '{user.role}' cannot do this.")
    if facility_id is not None and user.role != "platform_admin" and user.facility_id != facility_id:
        raise AccessDenied("You can only act for your own facility.")
