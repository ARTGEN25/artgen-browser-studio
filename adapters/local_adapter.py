#!/usr/bin/env python3
"""Filesystem adapter for local / offline Browser Studio runs.

The root directory defaults to ``$BROWSER_LOCAL_ROOT`` or
``~/.artgen_browser_os`` and mirrors ``ARTGEN_BROWSER_OS``::

    <root>/01_PROFILES
    <root>/02_GUIDANCE
    <root>/03_AUDITS
    <root>/04_EXPORTS
    <root>/05_LOGS
    <root>/credit_ledger.json
    <root>/quota_state.json
    <root>/05_LOGS/events.jsonl

No network, no Drive, no Apps Script.  Useful for deterministic tests and
local demos while keeping the same adapter contract as production.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .base import (
    BROWSER_WORKSPACE_KEYS,
    BrowserAdapter,
    WORKSPACE_FOLDERS,
    workspace_folder,
)


def _safe_name(value: Any, fallback: str, limit: int = 80) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._-")
    return (cleaned[:limit] or fallback)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class LocalAdapter(BrowserAdapter):
    """Filesystem-backed adapter implementing the BrowserAdapter contract."""

    def __init__(self, root: Optional[str] = None):
        if root is None:
            root = os.environ.get("BROWSER_LOCAL_ROOT") or str(Path.home() / ".artgen_browser_os")
        self.root = Path(str(root))
        self._ensure_layout()

    def _ensure_layout(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for name in WORKSPACE_FOLDERS.values():
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def _folder(self, workspace: str) -> Path:
        key = str(workspace or "").strip()
        if key not in BROWSER_WORKSPACE_KEYS:
            raise ValueError("unknown browser workspace: " + key)
        return self.root / workspace_folder(key)

    def _write_json(self, path: Path, obj: Any) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)

    def _event(self, event_type: str, payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        logs = self._folder("browser_logs")
        logs.mkdir(parents=True, exist_ok=True)
        body = dict(payload or {})
        body["event_type"] = event_type
        body["recorded_at"] = _now_iso()
        with (logs / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(body, sort_keys=True) + "\n")
        return {
            "status": "success",
            "ok": True,
            "event_type": event_type,
            "workspace": "browser_logs",
            "path": str((logs / "events.jsonl")),
        }

    # ---- artifacts -------------------------------------------------------
    def upload_profile(self, profile_name: str, path: str,
                       remote_name: Optional[str] = None) -> Dict[str, Any]:
        src = Path(path)
        if not src.is_file():
            return {"status": "error", "ok": False, "code": "FILE_MISSING"}
        safe = _safe_name(profile_name, "default", 40)
        name = _safe_name(remote_name or ("profile_%s.tar.gz.enc" % safe), "profile.tar.gz.enc")
        dest_dir = self._folder("browser_profiles") / safe
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        shutil.copyfile(src, dest)
        return {
            "status": "success",
            "ok": True,
            "workspace": "browser_profiles",
            "folder": workspace_folder("browser_profiles"),
            "profile_name": safe,
            "file_name": name,
            "path": str(dest),
            "bytes": dest.stat().st_size,
        }

    def download_profile(self, profile_name: str, dest: str,
                         remote_name: Optional[str] = None) -> Dict[str, Any]:
        safe = _safe_name(profile_name, "default", 40)
        name = _safe_name(remote_name or ("profile_%s.tar.gz.enc" % safe), "profile.tar.gz.enc")
        src = self._folder("browser_profiles") / safe / name
        if not src.is_file():
            return {"status": "success", "ok": True, "found": False,
                    "workspace": "browser_profiles", "file_name": name}
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
        return {
            "status": "success",
            "ok": True,
            "found": True,
            "workspace": "browser_profiles",
            "folder": workspace_folder("browser_profiles"),
            "profile_name": safe,
            "file_name": name,
            "path": str(target),
            "bytes": target.stat().st_size,
        }

    def upload_audit(self, task_id: str, path: str,
                     remote_name: Optional[str] = None) -> Dict[str, Any]:
        src = Path(path)
        if not src.is_file():
            return {"status": "error", "ok": False, "code": "FILE_MISSING"}
        safe = _safe_name(task_id, "manual", 60)
        name = _safe_name(remote_name or ("%s_browser_audit.tar.gz" % safe),
                          "manual_browser_audit.tar.gz")
        dest = self._folder("browser_audits") / name
        shutil.copyfile(src, dest)
        return {
            "status": "success",
            "ok": True,
            "workspace": "browser_audits",
            "folder": workspace_folder("browser_audits"),
            "file_name": name,
            "path": str(dest),
            "bytes": dest.stat().st_size,
        }

    # ---- events ----------------------------------------------------------
    def emit_session_ready(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._event("SESSION_READY", payload)

    def emit_pause_resume(self, event_type: str,
                          payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        ev = str(event_type or "").strip().upper()
        if ev not in ("SESSION_PAUSED", "SESSION_RESUMED", "BROWSER_RESUME_SNAPSHOT"):
            return {"status": "error", "ok": False, "code": "INVALID_EVENT"}
        return self._event(ev, payload)

    def emit_audit(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._event("BROWSER_AUDIT", payload)

    def emit_closed(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self._event("SESSION_CLOSED", payload)

    # ---- ledger / quota --------------------------------------------------
    def _load_ledger(self) -> Dict[str, Any]:
        path = self.root / "credit_ledger.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("sites"), list):
                return data
        except Exception:
            pass
        return {"sites": []}

    def _save_ledger(self, data: Dict[str, Any]) -> None:
        self._write_json(self.root / "credit_ledger.json", data)

    def consume_credit(self, site_name: str, amount: int = 1) -> Dict[str, Any]:
        site = str(site_name or "").strip()
        if not site:
            return {"status": "error", "ok": False, "code": "INVALID_REQUEST",
                    "allowed": False, "reason": "site_name_required"}
        try:
            qty = int(amount)
        except Exception:
            qty = 0
        if qty < 1:
            return {"status": "error", "ok": False, "code": "INVALID_REQUEST",
                    "allowed": False, "reason": "invalid_amount"}
        data = self._load_ledger()
        row = None
        for item in data["sites"]:
            if isinstance(item, dict) and str(item.get("site_name") or "") == site:
                row = item
                break
        if row is None:
            row = {"site_name": site, "quota_period": "daily",
                   "quota_limit": 0, "quota_used": 0, "status": "DISABLED"}
            data["sites"].append(row)
        status = str(row.get("status") or "AVAILABLE").upper()
        limit = int(row.get("quota_limit") or 0)
        used = int(row.get("quota_used") or 0)
        if status != "AVAILABLE":
            reason = "SITE_DISABLED" if status == "DISABLED" else "SITE_EXHAUSTED"
            self._save_ledger(data)
            return {"status": "error", "ok": False, "allowed": False,
                    "site_name": site, "reason": reason,
                    "remaining": max(0, limit - used)}
        if limit > 0 and used + qty > limit:
            row["status"] = "EXHAUSTED"
            self._save_ledger(data)
            return {"status": "error", "ok": False, "allowed": False,
                    "site_name": site, "reason": "QUOTA_EXHAUSTED",
                    "remaining": max(0, limit - used)}
        row["quota_used"] = used + qty
        row["last_used_at"] = _now_iso()
        remaining = (limit - row["quota_used"]) if limit > 0 else None
        if limit > 0 and row["quota_used"] >= limit:
            row["status"] = "EXHAUSTED"
        self._save_ledger(data)
        return {"status": "success", "ok": True, "allowed": True,
                "site_name": site, "amount": qty, "remaining": remaining}

    def _load_quota(self) -> Dict[str, Any]:
        path = self.root / "quota_state.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"stages": {}}

    def _save_quota(self, data: Dict[str, Any]) -> None:
        self._write_json(self.root / "quota_state.json", data)

    def quota_check(self, stage: str,
                    payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        st = str(stage or "").strip() or "browser_vision_tier3"
        data = self._load_quota()
        stages = data.setdefault("stages", {})
        row = stages.get(st)
        if not isinstance(row, dict):
            row = {"used": 0, "cap": int(os.environ.get("BROWSER_QUOTA_DEFAULT_CAP", "3"))}
            stages[st] = row
        used = int(row.get("used") or 0)
        cap = int(row.get("cap") or 0)
        if cap > 0 and used >= cap:
            return {"status": "success", "ok": True, "allowed": False,
                    "stage": st, "used": used, "cap": cap,
                    "reason": "STRONG_QUOTA_EXCEEDED"}
        row["used"] = used + 1
        self._save_quota(data)
        return {"status": "success", "ok": True, "allowed": True,
                "stage": st, "used": row["used"], "cap": cap, "reason": ""}
