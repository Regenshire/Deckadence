"""Per-installation ScryCheck credential in the current user's OS vault."""
from functools import lru_cache
import os
import re
import sys

from paths import RUNTIME_BASE_DIR
from runtime_lifecycle import installation_id

SERVICE = "Deckadence/ScryCheck/" + installation_id(RUNTIME_BASE_DIR)
ACCOUNT = "api-key"


@lru_cache(maxsize=1)
def _vault():
    # Use only native credential stores, never a plaintext keyring fallback.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


def read():
    override = os.environ.get("SCRYCHECK_API_KEY", "").strip()
    if override:
        return override
    try:
        return _vault().get_password(SERVICE, ACCOUNT) or ""
    except Exception:
        # A locked or absent desktop vault must not disable the other providers.
        return ""


def source():
    if os.environ.get("SCRYCHECK_API_KEY", "").strip():
        return "environment"
    return "vault" if read() else ""


def update(action, value=None):
    if os.environ.get("SCRYCHECK_API_KEY", "").strip():
        raise ValueError("The environment manages this key. Remove SCRYCHECK_API_KEY there to use Settings.")
    if action not in ("save", "remove"):
        raise ValueError("Choose Save key or Remove key.")
    if action == "save" and (not isinstance(value, str)
            or not re.fullmatch(r"sc_live_[!-~]{1,500}", value.strip())):
        raise ValueError("Enter the full ScryCheck API key beginning with sc_live_.")
    try:
        vault = _vault()
        if action == "save":
            vault.set_password(SERVICE, ACCOUNT, value.strip())
        elif vault.get_password(SERVICE, ACCOUNT):
            vault.delete_password(SERVICE, ACCOUNT)
    except Exception:
        raise ValueError("Could not update the system credential store. Check that it is installed and unlocked.") from None
