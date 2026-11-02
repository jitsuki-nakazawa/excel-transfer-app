from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


class InvalidCredentials(Exception):
    pass


class AuthenticationUnavailable(Exception):
    pass


def authenticate(system_id: str, password: str) -> str:
    if (
        not system_id
        or len(system_id) > 50
        or any(character.isspace() or character in "@\\\x00" for character in system_id)
        or not password
        or "\x00" in password
    ):
        raise InvalidCredentials
    if os.name != "nt":
        logger.error("Windows DirectoryServices is required for AD authentication.")
        raise AuthenticationUnavailable
    configured_bases = os.environ.get(
        "AD_SEARCH_BASE",
        "OU=ou田事地区ユーザー,DC=ad,DC=melco,DC=co,DC=jp;"
        "OU=ou姫事地区ユーザー,DC=ad,DC=melco,DC=co,DC=jp",
    )
    search_bases = list(dict.fromkeys(base.strip() for base in configured_bases.split(";") if base.strip()))
    if not search_bases:
        logger.error("AD_SEARCH_BASE must contain at least one search base.")
        raise AuthenticationUnavailable
    payload = {
        "system_id": system_id,
        "password": password,
        "host": os.environ.get("AD_HOST", "addrbook.tad.melco.co.jp"),
        "domain": os.environ.get("AD_DOMAIN", "ad.melco.co.jp"),
        "search_bases": search_bases,
    }
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    try:
        script = Path(__file__).with_name("authenticate_ad.ps1").read_text(encoding="utf-8")
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            input=json.dumps(payload, ensure_ascii=True).encode("utf-8"),
            capture_output=True,
            timeout=30 * len(search_bases),
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        logger.error("Windows AD authentication process failed: %s", type(error).__name__)
        raise AuthenticationUnavailable from None
    if result.returncode != 0:
        logger.error("Windows AD authentication process exited with code %s.", result.returncode)
        raise AuthenticationUnavailable
    try:
        response = json.loads(result.stdout.decode("utf-8-sig"))
    except (ValueError, UnicodeError):
        logger.error("Windows AD authentication returned an invalid response.")
        raise AuthenticationUnavailable from None
    if not isinstance(response, dict):
        logger.error("Windows AD authentication returned a non-object response.")
        raise AuthenticationUnavailable
    if response.get("status") == "invalid":
        raise InvalidCredentials
    if response.get("status") != "success":
        logger.error("Windows AD authentication failed; stage=%s, HRESULT=%s.",
                     response.get("stage"), response.get("hresult"))
        raise AuthenticationUnavailable
    authenticated_id = response.get("system_id")
    if not isinstance(authenticated_id, str) or authenticated_id.casefold() != system_id.casefold():
        logger.warning("Windows AD authentication returned an unexpected account ID.")
        raise InvalidCredentials
    return authenticated_id.upper()
