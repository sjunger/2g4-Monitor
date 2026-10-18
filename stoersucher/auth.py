"""Zugangsschutz: Passwort (Anmeldung mit Sitzungs-Cookie) und API-Token.

- Das Passwort wird nur als PBKDF2-SHA256-Hash gespeichert (``web.password_hash``).
- Der API-Token wird nur als SHA-256-Hash gespeichert (``web.api_token_hash``) und beim
  Erzeugen genau einmal angezeigt. Verwendung: Header ``Authorization: Bearer <token>``
  oder ``X-Api-Token: <token>`` oder Parameter ``?token=<token>`` (z. B. für Downloads).
- Das Sitzungs-Cookie ist mit HMAC signiert (Schlüssel in ``data/secret.key``) und
  enthält das Ablaufdatum. Es wird ungültig, sobald das Passwort geändert wird.
- Fehlversuche werden je IP-Adresse begrenzt (5 in 5 Minuten, dann 60 s Sperre).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

log = logging.getLogger(__name__)

PBKDF2_ITERATIONS = 200_000
COOKIE_NAME = "stoersucher_sitzung"
SESSION_DAYS = 30
MAX_FAILURES = 5
FAILURE_WINDOW_S = 300
LOCKOUT_S = 60
MIN_PASSWORD_LENGTH = 6


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(iterations, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(it))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def check_password_rules(password: str) -> str | None:
    """Fehlermeldung oder ``None``."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Das Passwort muss mindestens {MIN_PASSWORD_LENGTH} Zeichen lang sein."
    return None


class Auth:
    def __init__(self, web_cfg_getter, data_dir_getter):
        """``web_cfg_getter()`` liefert den aktuellen Abschnitt ``[web]``,
        ``data_dir_getter()`` das Datenverzeichnis (für den Signaturschlüssel)."""
        self._web = web_cfg_getter
        self._data_dir = data_dir_getter
        self._secret: bytes | None = None
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._locked_until: dict[str, float] = {}

    # --- Zustand ----------------------------------------------------------------------

    @property
    def password_set(self) -> bool:
        return bool(self._web().get("password_hash"))

    @property
    def token_set(self) -> bool:
        return bool(self._web().get("api_token_hash"))

    @property
    def required(self) -> bool:
        """Schutz aktiv, sobald ein Passwort oder ein Token eingerichtet ist."""
        return self.password_set or self.token_set

    def _key(self) -> bytes:
        if self._secret is None:
            path = Path(self._data_dir()) / "secret.key"
            try:
                self._secret = path.read_bytes()
                if len(self._secret) < 32:
                    raise ValueError("zu kurz")
            except (OSError, ValueError):
                path.parent.mkdir(parents=True, exist_ok=True)
                self._secret = secrets.token_bytes(32)
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(self._secret)
                log.info("Neuer Signaturschlüssel für Sitzungen erzeugt", extra={"path": str(path)})
        return self._secret

    # --- Sitzungen -------------------------------------------------------------------------

    def _sign(self, expires: int) -> str:
        # Passwort-Hash fließt ein: Passwortänderung macht alle Sitzungen ungültig
        msg = f"{expires}.{self._web().get('password_hash', '')}".encode()
        return hmac.new(self._key(), msg, hashlib.sha256).hexdigest()

    def make_session(self, now: float | None = None) -> tuple[str, int]:
        expires = int((now or time.time()) + SESSION_DAYS * 86400)
        return f"{expires}.{self._sign(expires)}", SESSION_DAYS * 86400

    def check_session(self, value: str | None, now: float | None = None) -> bool:
        if not value or "." not in value:
            return False
        exp_s, sig = value.split(".", 1)
        try:
            expires = int(exp_s)
        except ValueError:
            return False
        if expires < (now or time.time()):
            return False
        return hmac.compare_digest(sig, self._sign(expires))

    def check_token(self, token: str | None) -> bool:
        stored = self._web().get("api_token_hash", "")
        return bool(token and stored) and hmac.compare_digest(hash_token(token), stored)

    # --- Fehlversuche ----------------------------------------------------------------------

    def locked(self, ip: str, now: float | None = None) -> float:
        """Verbleibende Sperrzeit in Sekunden (0 = nicht gesperrt)."""
        now = now or time.time()
        return max(0.0, self._locked_until.get(ip, 0) - now)

    def record_failure(self, ip: str, now: float | None = None) -> None:
        now = now or time.time()
        q = self._failures[ip]
        q.append(now)
        while q and q[0] < now - FAILURE_WINDOW_S:
            q.popleft()
        # alte Einträge anderer Adressen gelegentlich aufräumen (Speicher begrenzt halten)
        if len(self._failures) > 1000:
            for k in [k for k, v in self._failures.items() if not v or v[-1] < now - FAILURE_WINDOW_S]:
                self._failures.pop(k, None)
        if len(q) >= MAX_FAILURES:
            self._locked_until[ip] = now + LOCKOUT_S
            q.clear()
            log.warning("Anmeldung gesperrt nach zu vielen Fehlversuchen", extra={"ip": ip, "sperre_s": LOCKOUT_S})

    def record_success(self, ip: str) -> None:
        self._failures.pop(ip, None)
        self._locked_until.pop(ip, None)

    def login(self, ip: str, password: str) -> tuple[bool, str]:
        """Passwort prüfen. Gibt (Erfolg, Meldung) zurück."""
        wait = self.locked(ip)
        if wait:
            return False, f"Zu viele Fehlversuche – bitte {int(wait) + 1} s warten."
        stored = self._web().get("password_hash", "")
        # auch der API-Token wird als Anmeldung akzeptiert (z. B. wenn nur ein Token eingerichtet ist)
        if (stored and verify_password(password, stored)) or self.check_token(password):
            self.record_success(ip)
            log.info("Anmeldung erfolgreich", extra={"ip": ip})
            return True, ""
        self.record_failure(ip)
        log.warning("Anmeldung fehlgeschlagen", extra={"ip": ip})
        return False, "Passwort falsch."
