#!/usr/bin/env python3
"""Lesson 11 - Who is allowed to do that?

    python3 learn/lesson11_who_may_do_what.py

Lesson 7 proved that a message came from a node the mission knows. That is a
different question from whether the *person* behind it is allowed to send it.
A rover's key proves the rover sent it. Nothing about a key says the engineer
who typed the command may drive a rover, or read the science, or create
another account.

That question is settled on Earth, before anything is sealed, and it is
settled the same way every time: the token says who you are, the database
says what you may do, and both the answer and the refusal are written down.

Python you will meet
    sets and set unions, dict-of-sets as a capability matrix, StrEnum,
    custom exceptions, decorators-by-hand, and hashing a password properly

Mars you will meet
    four roles, permission checks per request, why the token is not trusted
    for authorization, and why a denial is a more valuable log line than a
    success

The real thing
    marsnet/api/auth.py (Role, Permission, ROLE_PERMISSIONS, Principal,
                         AuthService.login, principal_from_token)
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from dataclasses import dataclass, field
from enum import StrEnum

from toolkit import head, show, try_this


class Role(StrEnum):
    SUPERADMIN = "superadmin"
    ADMIN = "admin"
    ENGINEER = "engineer"
    VIEWER = "viewer"


class Permission(StrEnum):
    READ_FLEET = "read:fleet"
    READ_SCIENCE = "read:science"
    READ_SECURITY = "read:security"
    READ_AUDIT = "read:audit"
    SEND_COMMAND = "cmd:send"
    ABORT_COMMAND = "cmd:abort"
    MANAGE_MISSION = "mission:manage"
    MANAGE_USERS = "users:manage"
    ROTATE_KEYS = "keys:rotate"


# The capability matrix, built by union so each role is a strict superset of
# the one below it. Writing it this way is the point: you cannot accidentally
# give an engineer something an admin lacks, and during an incident nobody
# has to hold a two-dimensional table in their head. `|` is set union.
_VIEWER = {Permission.READ_FLEET, Permission.READ_SCIENCE}
_ENGINEER = _VIEWER | {Permission.SEND_COMMAND, Permission.ABORT_COMMAND}
_ADMIN = _ENGINEER | {Permission.MANAGE_MISSION, Permission.READ_SECURITY,
                      Permission.READ_AUDIT}
_SUPERADMIN = _ADMIN | {Permission.MANAGE_USERS, Permission.ROTATE_KEYS}

ROLE_PERMISSIONS: dict[Role, set[Permission]] = {
    Role.VIEWER: _VIEWER,
    Role.ENGINEER: _ENGINEER,
    Role.ADMIN: _ADMIN,
    Role.SUPERADMIN: _SUPERADMIN,
}


class AuthError(Exception):
    """Bad credentials. Deliberately vague to the client - see below."""


class Forbidden(Exception):
    def __init__(self, permission: Permission) -> None:
        super().__init__(f"requires {permission}")
        self.permission = permission


@dataclass
class Principal:
    """Who is making this request, and what that lets them do."""

    username: str
    role: Role

    def may(self, perm: Permission) -> bool:
        return perm in ROLE_PERMISSIONS[self.role]

    def require(self, perm: Permission) -> None:
        """Raise unless allowed. Two lines, called at the top of everything."""
        if not self.may(perm):
            raise Forbidden(perm)


# ---- storing a password -----------------------------------------------------


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    """Never store a password. Store something you can check it against.

    Three things are happening here and all three matter:

    * **scrypt**, not sha256. A plain hash is far too fast: a graphics card
      does billions a second, so a stolen table of them is a stolen table of
      passwords. scrypt is deliberately slow and memory-hungry.
    * **A random salt per user.** Without it, two people with the same
      password have the same hash, and one cracked hash cracks both.
    * **The salt is stored in the clear** alongside the hash. It is not a
      secret; its whole job is to be different every time.
    """
    salt = salt or os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1,
                            dklen=32)
    return digest.hex(), salt.hex()


def verify_password(password: str, pw_hash: str, pw_salt: str) -> bool:
    candidate, _ = hash_password(password, bytes.fromhex(pw_salt))
    return hmac.compare_digest(candidate, pw_hash)   # constant time, as in lesson 7


# ---- the server -------------------------------------------------------------


@dataclass
class User:
    username: str
    role: Role
    pw_hash: str
    pw_salt: str
    failed_logins: int = 0
    locked_until: float = 0.0


@dataclass
class Server:
    """A miniature of the operator API: users, tokens, audit, and endpoints."""

    users: dict[str, User] = field(default_factory=dict)
    audit_log: list[dict] = field(default_factory=list)
    tokens: dict[str, str] = field(default_factory=dict)   # token -> username

    MAX_FAILED_LOGINS = 3
    LOCKOUT_S = 900.0

    def audit(self, username: str | None, action: str, outcome: str,
              detail: str = "") -> None:
        """Write it down. Every time, success or failure.

        The failures are the valuable half. A successful read is one of
        thousands; a denial is somebody finding out where their authority
        ends, and a *pattern* of denials is somebody mapping the system.
        """
        self.audit_log.append({"at": time.time(), "username": username,
                               "action": action, "outcome": outcome,
                               "detail": detail})

    def create_user(self, username: str, password: str, role: Role) -> None:
        if len(password) < 12:
            raise ValueError("password must be at least 12 characters")
        pw_hash, pw_salt = hash_password(password)
        self.users[username] = User(username, role, pw_hash, pw_salt)
        self.audit("system", "user.create", "success", f"{username} as {role}")

    def login(self, username: str, password: str) -> str:
        user = self.users.get(username)

        if user is None:
            # Burn comparable time on an unknown user. Otherwise "no such
            # user" returns in a microsecond and "wrong password" takes a
            # tenth of a second, and an attacker can enumerate your staff
            # with a stopwatch.
            hash_password(password)
            self.audit(username, "auth.login", "failure", "unknown_user")
            raise AuthError("invalid credentials")

        if time.time() < user.locked_until:
            self.audit(username, "auth.login", "failure", "locked")
            raise AuthError("invalid credentials")

        if not verify_password(password, user.pw_hash, user.pw_salt):
            user.failed_logins += 1
            if user.failed_logins >= self.MAX_FAILED_LOGINS:
                user.locked_until = time.time() + self.LOCKOUT_S
            self.audit(username, "auth.login", "failure",
                       f"bad_password (attempt {user.failed_logins})")
            # The same message for every failure above. The client learns
            # nothing about which part was wrong; the audit log records
            # exactly which part was wrong. That asymmetry is the design.
            raise AuthError("invalid credentials")

        user.failed_logins = 0
        token = hashlib.sha256(f"{username}{time.time()}".encode()).hexdigest()[:16]
        self.tokens[token] = username
        self.audit(username, "auth.login", "success")
        return token

    def principal(self, token: str) -> Principal:
        """Turn a token into a Principal - by reading the database.

        This is the single most important line in the file. The token
        identifies *who*; the database decides *what*. A token minted an
        hour ago, when its holder was an admin, gets whatever role that
        username has right now.

        Put the role inside the token instead - which is the obvious
        implementation, and a very common one - and a demotion does not
        take effect until the old token expires. Somebody removed from the
        mission keeps their access for the rest of the hour.
        """
        username = self.tokens.get(token)
        if username is None or username not in self.users:
            raise AuthError("invalid token")
        return Principal(username, self.users[username].role)

    # --- endpoints -----------------------------------------------------------

    def _guard(self, token: str, perm: Permission, action: str) -> Principal:
        who = self.principal(token)
        try:
            who.require(perm)
        except Forbidden:
            self.audit(who.username, action, "denied", f"requires {perm}")
            raise
        self.audit(who.username, action, "success")
        return who

    def get_fleet(self, token: str) -> str:
        self._guard(token, Permission.READ_FLEET, "GET /fleet")
        return "6 rovers, 4 nominal, 1 safe, 1 hibernating"

    def send_command(self, token: str, rover: str, depth_in: float) -> str:
        who = self._guard(token, Permission.SEND_COMMAND,
                          f"POST /fleet/{rover}/command")
        # Authorization first, validation second. Refusing a bad depth to
        # somebody who was never allowed to command tells them the endpoint
        # exists and what shape it wants.
        if not 6.0 <= depth_in <= 12.0:
            raise ValueError(f'depth {depth_in}" outside the 6-12" envelope')
        return f"202 accepted: {rover} probe_down {depth_in}\" by {who.username}"

    def get_audit(self, token: str) -> list[dict]:
        self._guard(token, Permission.READ_AUDIT, "GET /security/audit")
        return self.audit_log

    def create_account(self, token: str, username: str, password: str,
                       role: Role) -> str:
        self._guard(token, Permission.MANAGE_USERS, "POST /admin/users")
        self.create_user(username, password, role)
        return f"201 created: {username} as {role}"


def main() -> int:
    head("Four roles, and where each one stops")
    for role in (Role.VIEWER, Role.ENGINEER, Role.ADMIN, Role.SUPERADMIN):
        perms = sorted(str(p) for p in ROLE_PERMISSIONS[role])
        show(role, ", ".join(perms))
    print()
    print("  Each row contains every row above it. A role is a *position on")
    print("  a staircase*, not a bag of unrelated flags.")

    server = Server()
    server.create_user("v.reyes", "viewer-password-1", Role.VIEWER)
    server.create_user("k.varga", "engineer-password-1", Role.ENGINEER)
    server.create_user("director.chen", "admin-password-1", Role.ADMIN)

    head("The same request, sent by three people")
    tokens = {name: server.login(name, pw) for name, pw in (
        ("v.reyes", "viewer-password-1"),
        ("k.varga", "engineer-password-1"),
        ("director.chen", "admin-password-1"),
    )}
    for name, token in tokens.items():
        try:
            result = server.send_command(token, "rover-01", 8.0)
            show(name, result)
        except Forbidden as exc:
            show(name, f"403 forbidden - {exc}")

    head("And the same, one row further up the staircase")
    for name, token in tokens.items():
        try:
            server.get_audit(token)
            show(f"{name} reads the audit log", "200 ok")
        except Forbidden as exc:
            show(f"{name} reads the audit log", f"403 forbidden - {exc}")
    for name, token in tokens.items():
        try:
            show(name, server.create_account(token, "mallory", "hunter2hunter2",
                                             Role.SUPERADMIN))
        except Forbidden as exc:
            show(f"{name} creates a superadmin", f"403 forbidden - {exc}")

    head("A demotion takes effect on the next request, not at logout")
    token = tokens["director.chen"]
    show("director.chen, admin, reads audit", "200 ok")
    server.users["director.chen"].role = Role.VIEWER
    try:
        server.get_audit(token)
    except Forbidden as exc:
        show("same token, one second later", f"403 forbidden - {exc}")
    print()
    print("  The token did not change. It is still valid, still unexpired,")
    print("  still the same string. What changed was one row in a database,")
    print("  and the answer changed with it, because the role was never in")
    print("  the token to begin with.")

    head("An attacker probing the API leaves a trail")
    try:
        server.login("k.varga", "guess-1")
    except AuthError:
        pass
    try:
        server.login("k.varga", "guess-2")
    except AuthError:
        pass
    try:
        server.login("does-not-exist", "guess-3")
    except AuthError:
        pass
    denials = [row for row in server.audit_log
               if row["outcome"] in ("failure", "denied")]
    for row in denials:
        show(f"{row['username'] or '-':<16} {row['action']}",
             f"{row['outcome']}  {row['detail']}")
    print()
    print("  Every refusal in this run, attributed. The client was told")
    print("  'invalid credentials' three times and learned nothing; the log")
    print("  knows which account was probed, how many times, and that")
    print("  somebody guessed at a username that does not exist.")

    try_this("""
    1. Put the role inside the token - make principal() read it from there
       instead of from self.users. Re-run the demotion section and watch the
       revoked admin keep reading the audit log.
    2. Give ENGINEER the MANAGE_MISSION permission directly instead of
       through the union. Now write down, from the code alone, whether an
       engineer outranks an admin. That confusion is what the staircase
       construction exists to prevent.
    3. Make login() say "no such user" and "wrong password" separately.
       Then write the four-line script that enumerates every account.
    4. Add a permission for reading raw telemetry and decide which role gets
       it. Notice that this is a mission decision, not a coding one.
    5. Run scripts/role_matrix.py against the real API. It logs in as four
       different people and sends the same seven requests. The 403s are real
       ones, and they land in the real audit log.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
