#!/usr/bin/env python3
"""SaaS adapter contract for ARTGEN Browser Studio.

Every backend that Browser Studio can run against implements
:class:`BrowserAdapter`.  Production uses ``artgen_bridge.py`` (Apps Script
Brain + Drive via the ARTGEN gateway); local/offline runs use
``local_adapter.py`` (plain filesystem under one root directory).

The adapter layer owns *transport only*.  Browser modules keep their local
audit, domain policy, 3-tier ladder and control-plane behaviour; events and
artifacts leave the runner through one of these methods.

Workspace isolation
-------------------
Browser artifacts never touch ``ARTGEN_OS/04_DATA_OUTPUTS``.  The five
explicit ``browser_*`` keys map 1:1 onto ``ARTGEN_BROWSER_OS/`` folders:

    browser_profiles  -> 01_PROFILES
    browser_guidance  -> 02_GUIDANCE
    browser_audits    -> 03_AUDITS
    browser_exports   -> 04_EXPORTS
    browser_logs      -> 05_LOGS
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Tuple

BROWSER_WORKSPACE_KEYS: Tuple[str, ...] = (
    "browser_profiles",
    "browser_guidance",
    "browser_audits",
    "browser_exports",
    "browser_logs",
)

WORKSPACE_FOLDERS: Dict[str, str] = {
    "browser_profiles": "01_PROFILES",
    "browser_guidance": "02_GUIDANCE",
    "browser_audits": "03_AUDITS",
    "browser_exports": "04_EXPORTS",
    "browser_logs": "05_LOGS",
}

BROWSER_OS_NAME = "ARTGEN_BROWSER_OS"
BROWSER_LEDGER_NAME = "ARTGEN_Browser_Ledger"


class AdapterError(RuntimeError):
    """Raised when an adapter is misconfigured or cannot complete a call."""


def workspace_folder(workspace: str) -> str:
    """Return the ARTGEN_BROWSER_OS folder for a browser workspace key."""
    key = str(workspace or "").strip()
    if key not in WORKSPACE_FOLDERS:
        raise AdapterError("unknown browser workspace: " + key)
    return WORKSPACE_FOLDERS[key]


class BrowserAdapter(ABC):
    """Transport contract shared by the Brain bridge and local filesystem."""

    workspace_keys = BROWSER_WORKSPACE_KEYS

    # ---- artifacts -------------------------------------------------------
    @abstractmethod
    def upload_profile(self, profile_name: str, path: str,
                       remote_name: Optional[str] = None) -> Dict[str, Any]:
        """Store an encrypted browser profile archive."""

    @abstractmethod
    def download_profile(self, profile_name: str, dest: str,
                         remote_name: Optional[str] = None) -> Dict[str, Any]:
        """Restore an encrypted browser profile archive to ``dest``."""

    @abstractmethod
    def upload_audit(self, task_id: str, path: str,
                     remote_name: Optional[str] = None) -> Dict[str, Any]:
        """Store a packed ``<task>_browser_audit.tar.gz`` archive."""

    # ---- lifecycle / control events -------------------------------------
    @abstractmethod
    def emit_session_ready(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST ``SESSION_READY`` for a browser session."""

    @abstractmethod
    def emit_pause_resume(self, event_type: str,
                          payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """POST ``SESSION_PAUSED``, ``SESSION_RESUMED`` or
        ``BROWSER_RESUME_SNAPSHOT``."""

    @abstractmethod
    def emit_audit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST the final ``BROWSER_AUDIT`` summary."""

    @abstractmethod
    def emit_closed(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST ``SESSION_CLOSED``."""

    # ---- credit ledger / quota ------------------------------------------
    @abstractmethod
    def consume_credit(self, site_name: str, amount: int = 1) -> Dict[str, Any]:
        """Consume one or more site credits; fail closed on backend errors."""

    @abstractmethod
    def quota_check(self, stage: str,
                    payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Check whether ``stage`` may spend strong/vision quota."""
