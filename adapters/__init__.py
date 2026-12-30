"""Browser Studio SaaS adapters (Brain bridge + local filesystem)."""

from .base import (
    AdapterError,
    BROWSER_LEDGER_NAME,
    BROWSER_OS_NAME,
    BROWSER_WORKSPACE_KEYS,
    BrowserAdapter,
    WORKSPACE_FOLDERS,
    workspace_folder,
)
from .artgen_bridge import ArtgenBridgeAdapter, mask_secret_text
from .local_adapter import LocalAdapter

__all__ = [
    "AdapterError",
    "ArtgenBridgeAdapter",
    "BROWSER_LEDGER_NAME",
    "BROWSER_OS_NAME",
    "BROWSER_WORKSPACE_KEYS",
    "BrowserAdapter",
    "LocalAdapter",
    "WORKSPACE_FOLDERS",
    "mask_secret_text",
    "workspace_folder",
]


def get_adapter(mode: str = "", **kwargs):
    """Select ``bridge`` or ``local``; defaults to bridge when configured."""
    import os

    choice = str(mode or os.environ.get("BROWSER_ADAPTER") or "").strip().lower()
    if not choice:
        choice = "bridge" if os.environ.get("APPS_SCRIPT_URL") and os.environ.get("APPS_SCRIPT_TOKEN") else "local"
    if choice in ("bridge", "artgen", "artgen_bridge"):
        return ArtgenBridgeAdapter(**kwargs)
    if choice in ("local", "filesystem", "fs"):
        return LocalAdapter(**kwargs)
    raise AdapterError("unknown adapter mode: " + choice)
