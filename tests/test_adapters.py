#!/usr/bin/env python3
"""Deterministic tests for the Browser Studio SaaS adapters.

Loopback only: a local HTTP server stands in for the Apps Script Brain and
Google Drive resumable upload endpoint. No real tokens or URLs are used.
"""

import base64
import http.server
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import adapters  # noqa: E402
from adapters.base import (  # noqa: E402
    BROWSER_WORKSPACE_KEYS,
    BrowserAdapter,
    WORKSPACE_FOLDERS,
)
from adapters.artgen_bridge import ArtgenBridgeAdapter  # noqa: E402
from adapters.local_adapter import LocalAdapter  # noqa: E402

FAKE_TOKEN = "secret-token-test-12345"
FAKE_URL = "https://script.example.invalid/exec"


def _free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class _MockBrain:
    def __init__(self):
        self.events = []
        self.busy_left = {}
        self.upload_blob = b""
        self.registered = []
        self.includes_secret = False
        self.server = None
        self.thread = None
        self.port = 0
        self.base = ""

    def start(self):
        self.port = _free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, obj):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8"))
                except Exception:
                    data = {}
                token = self.headers.get("x-artgen-token") or ""
                ev = str(data.get("event_type") or "")
                outer.events.append({"event": ev, "data": data, "token_header": token})
                left = outer.busy_left.get(ev, 0)
                if left > 0:
                    outer.busy_left[ev] = left - 1
                    return self._send(200, {
                        "status": "forwarded",
                        "ok": False,
                        "apps_script": {"status": "error", "code": "ERR_BUSY",
                                        "retryable": True, "message": "Busy"},
                    })
                if ev == "REQUEST_DRIVE_URL":
                    return self._send(200, {
                        "status": "success",
                        "apps_script": {
                            "status": "success",
                            "upload_url": outer.base + "/upload/file-up-1",
                            "folder_id": "browser-folder-1",
                            "workspace": data.get("workspace"),
                        },
                    })
                if ev == "REGISTER_ARTIFACT":
                    outer.registered.append(data)
                    return self._send(200, {
                        "status": "success",
                        "apps_script": {"status": "success", "registered": True,
                                        "file_id": data.get("file_id")},
                    })
                if ev == "BROWSER_AUDIT" and outer.includes_secret:
                    return self._send(500, {
                        "status": "error",
                        "message": "failed posting to %s with token %s" % (FAKE_URL, FAKE_TOKEN),
                        "token": FAKE_TOKEN,
                    })
                return self._send(200, {
                    "status": "success",
                    "apps_script": {"status": "success", "event": ev,
                                    "allowed": data.get("allowed", True)},
                })

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                action = (qs.get("action") or [""])[0]
                outer.events.append({"event": action, "query": qs})
                if action == "download_asset_chunk":
                    offset = int((qs.get("offset") or ["0"])[0])
                    blob = outer.upload_blob
                    chunk = blob[offset:offset + 4]
                    return self._send(200, {
                        "status": "success",
                        "apps_script": {
                            "status": "success",
                            "chunk_base64": base64.b64encode(chunk).decode(),
                            "eof": bool(offset + len(chunk) >= len(blob)),
                            "total_size": len(blob),
                        },
                    })
                return self._send(200, {"status": "success"})

            def do_PUT(self):
                length = int(self.headers.get("Content-Length") or 0)
                outer.upload_blob = self.rfile.read(length) if length else b""
                return self._send(200, {"id": "file-up-1", "name": "uploaded"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()


def test_contract_and_workspaces():
    required = {
        "upload_profile", "download_profile", "upload_audit",
        "emit_session_ready", "emit_pause_resume", "emit_audit",
        "emit_closed", "consume_credit", "quota_check",
    }
    assert required.issubset(set(BrowserAdapter.__abstractmethods__)), sorted(
        BrowserAdapter.__abstractmethods__)
    assert len(BROWSER_WORKSPACE_KEYS) == 5, BROWSER_WORKSPACE_KEYS
    assert all(k.startswith("browser_") for k in BROWSER_WORKSPACE_KEYS)
    assert set(BROWSER_WORKSPACE_KEYS) == set(WORKSPACE_FOLDERS)
    assert WORKSPACE_FOLDERS == {
        "browser_profiles": "01_PROFILES",
        "browser_guidance": "02_GUIDANCE",
        "browser_audits": "03_AUDITS",
        "browser_exports": "04_EXPORTS",
        "browser_logs": "05_LOGS",
    }
    for cls in (ArtgenBridgeAdapter, LocalAdapter):
        for name in required:
            assert callable(getattr(cls, name, None)), (cls.__name__, name)
        assert not inspect_is_abstract(cls), cls
    print("PASS contract_and_workspaces")


def inspect_is_abstract(cls):
    try:
        return bool(getattr(cls, "__abstractmethods__", set()))
    except Exception:
        return False


def test_bridge_retry_and_masking():
    mock = _MockBrain()
    mock.start()
    sleeps = []
    try:
        adapter = ArtgenBridgeAdapter(
            base_url=mock.base, token=FAKE_TOKEN,
            sleep=lambda s: sleeps.append(s),
        )
        # 3x ERR_BUSY envelope then success on attempt 4 (delays 3,7,15).
        mock.busy_left["SESSION_READY"] = 3
        res = adapter.emit_session_ready({"run_id": "r1", "mode": "BROWSER_LIVE"})
        assert res["status"] == "success", res
        assert res["attempts"] == 4, res
        assert sleeps == [3, 7, 15], sleeps
        assert len([e for e in mock.events if e["event"] == "SESSION_READY"]) == 4

        # Body/header both carry the token; response never echoes it.
        assert all(e["token_header"] == FAKE_TOKEN for e in mock.events)
        assert FAKE_TOKEN not in json.dumps(res)

        # Exhausted retries return a scrubbed error envelope after 4 attempts.
        sleeps.clear()
        mock.busy_left["SESSION_PAUSED"] = 10
        res2 = adapter.emit_pause_resume("SESSION_PAUSED", {"run_id": "r1"})
        assert res2["status"] == "error" and res2["code"] == "ERR_BUSY", res2
        assert res2["attempts"] == 4, res2
        assert sleeps == [3, 7, 15], sleeps

        # Fatal HTTP 500 is retried to the cap and scrubbed of URL + token.
        mock.includes_secret = True
        sleeps.clear()
        res3 = adapter.emit_audit({"task_id": "t1"})
        assert res3["status"] == "error", res3
        blob = json.dumps(res3)
        assert FAKE_TOKEN not in blob and "http" not in blob, blob
        assert "<masked>" in blob and "<url>" in blob, blob
        assert sleeps == [3, 7, 15], sleeps

        # Invalid event fails fast, no HTTP call.
        bad = adapter.emit_pause_resume("NOT_EVENT", {})
        assert bad["status"] == "error" and bad["code"] == "INVALID_EVENT", bad
    finally:
        mock.stop()
    print("PASS bridge_retry_and_masking")


def test_bridge_upload_download_and_quota():
    mock = _MockBrain()
    mock.start()
    tmp = Path(tempfile.mkdtemp(prefix="adapter_test_"))
    try:
        adapter = ArtgenBridgeAdapter(base_url=mock.base, token=FAKE_TOKEN,
                                      sleep=lambda _s: None)
        profile = tmp / "profile_work.tar.gz.enc"
        profile.write_bytes(b"encrypted-profile-bytes")
        up = adapter.upload_profile("work", str(profile))
        assert up["status"] == "success" and up["ok"] is True, up
        assert up["workspace"] == "browser_profiles", up
        assert up["file_id"] == "file-up-1", up
        assert mock.upload_blob == b"encrypted-profile-bytes"
        assert FAKE_TOKEN not in json.dumps(up)
        req = next(e for e in mock.events if e["event"] == "REQUEST_DRIVE_URL")
        assert req["data"]["workspace"] == "browser_profiles"
        assert req["data"]["file_name"] == "profile_work.tar.gz.enc"
        assert mock.registered and mock.registered[0]["workspace"] == "browser_profiles"
        assert mock.registered[0]["file_id"] == "file-up-1"
        assert mock.registered[0]["token"] == FAKE_TOKEN

        # Download uses chunked GET on the browser workspace.
        dest = tmp / "restored" / "profile.enc"
        dl = adapter.download_profile("work", str(dest))
        assert dl["status"] == "success" and dl["bytes"] == len(mock.upload_blob), dl
        assert dest.read_bytes() == mock.upload_blob
        chunk_calls = [e for e in mock.events if e["event"] == "download_asset_chunk"]
        assert len(chunk_calls) >= 2
        assert chunk_calls[0]["query"]["workspace"] == ["browser_profiles"]
        assert FAKE_TOKEN not in json.dumps(dl)

        # Audit uploads land in browser_audits.
        audit = tmp / "t1_browser_audit.tar.gz"
        audit.write_bytes(b"audit-tar")
        au = adapter.upload_audit("t1", str(audit))
        assert au["status"] == "success" and au["workspace"] == "browser_audits", au

        # Credit consumption + quota check forward expected events.
        cr = adapter.consume_credit("replicate", 2)
        assert cr["status"] == "success" and cr["allowed"] is True, cr
        qc = adapter.quota_check("browser_vision_tier3", {"task_id": "t1"})
        assert qc["status"] == "success" and qc["allowed"] is True, qc
        assert qc["stage"] == "browser_vision_tier3", qc
        events = [e["event"] for e in mock.events]
        assert "CREDIT_LEDGER_USE" in events and "QUOTA_CHECK" in events
    finally:
        mock.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS bridge_upload_download_and_quota")


def test_local_adapter():
    tmp = Path(tempfile.mkdtemp(prefix="local_adapter_"))
    saved = os.environ.get("BROWSER_QUOTA_DEFAULT_CAP")
    os.environ["BROWSER_QUOTA_DEFAULT_CAP"] = "1"
    try:
        adapter = LocalAdapter(root=str(tmp))
        for folder in WORKSPACE_FOLDERS.values():
            assert (tmp / folder).is_dir(), folder

        profile = tmp / "in.enc"
        profile.write_bytes(b"local-profile")
        up = adapter.upload_profile("work", str(profile))
        assert up["status"] == "success", up
        assert (tmp / "01_PROFILES" / "work" / "profile_work.tar.gz.enc").is_file()

        dest = tmp / "out.enc"
        dl = adapter.download_profile("work", str(dest))
        assert dl["found"] is True and dest.read_bytes() == b"local-profile", dl
        missing = adapter.download_profile("nope", str(tmp / "missing.enc"))
        assert missing.get("found") is False, missing

        audit = tmp / "task_browser_audit.tar.gz"
        audit.write_bytes(b"audit")
        au = adapter.upload_audit("task", str(audit))
        assert au["status"] == "success", au
        assert (tmp / "03_AUDITS" / "task_browser_audit.tar.gz").is_file()

        for fn, args in (
            (adapter.emit_session_ready, ({"mode": "BROWSER_LIVE"},)),
            (adapter.emit_pause_resume, ("SESSION_PAUSED", {"reason": "captcha"})),
            (adapter.emit_pause_resume, ("BROWSER_RESUME_SNAPSHOT", {"note": "x"})),
            (adapter.emit_audit, ({"task_id": "task"},)),
            (adapter.emit_closed, ({"run_id": "1"},)),
        ):
            res = fn(*args)
            assert res["status"] == "success" and res["ok"] is True, res
        bad = adapter.emit_pause_resume("BAD", {})
        assert bad["status"] == "error", bad
        lines = (tmp / "05_LOGS" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        assert [json.loads(line)["event_type"] for line in lines] == [
            "SESSION_READY", "SESSION_PAUSED", "BROWSER_RESUME_SNAPSHOT",
            "BROWSER_AUDIT", "SESSION_CLOSED",
        ]

        # Credit ledger: seed a limited site and exhaust it.
        ledger = {"sites": [{"site_name": "site-a", "quota_limit": 2,
                             "quota_used": 0, "status": "AVAILABLE"}]}
        (tmp / "credit_ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        ok = adapter.consume_credit("site-a", 1)
        assert ok["allowed"] is True and ok["remaining"] == 1, ok
        ok2 = adapter.consume_credit("site-a", 1)
        assert ok2["allowed"] is True and ok2["remaining"] == 0, ok2
        denied = adapter.consume_credit("site-a", 1)
        assert denied["allowed"] is False and denied["reason"] in (
            "QUOTA_EXHAUSTED", "SITE_EXHAUSTED"), denied
        missing_site = adapter.consume_credit("unknown", 1)
        assert missing_site["allowed"] is False, missing_site

        q1 = adapter.quota_check("browser_vision_tier3")
        assert q1["allowed"] is True, q1
        q2 = adapter.quota_check("browser_vision_tier3")
        assert q2["allowed"] is False and q2["reason"] == "STRONG_QUOTA_EXCEEDED", q2
    finally:
        if saved is None:
            os.environ.pop("BROWSER_QUOTA_DEFAULT_CAP", None)
        else:
            os.environ["BROWSER_QUOTA_DEFAULT_CAP"] = saved
        shutil.rmtree(tmp, ignore_errors=True)
    print("PASS local_adapter")


def test_get_adapter():
    a = adapters.get_adapter("local", root=tempfile.mkdtemp(prefix="sel_"))
    assert isinstance(a, LocalAdapter)
    # Bridge selection without env fails closed with a clear error.
    saved_url = os.environ.pop("APPS_SCRIPT_URL", None)
    saved_tok = os.environ.pop("APPS_SCRIPT_TOKEN", None)
    try:
        try:
            adapters.get_adapter("bridge")
        except adapters.AdapterError:
            pass
        else:
            raise AssertionError("bridge without env must fail")
    finally:
        if saved_url is not None:
            os.environ["APPS_SCRIPT_URL"] = saved_url
        if saved_tok is not None:
            os.environ["APPS_SCRIPT_TOKEN"] = saved_tok
    shutil.rmtree(a.root, ignore_errors=True)
    print("PASS get_adapter")


def main():
    tests = [
        ("contract and workspaces", test_contract_and_workspaces),
        ("bridge retry and token masking", test_bridge_retry_and_masking),
        ("bridge upload/download/quota", test_bridge_upload_download_and_quota),
        ("local adapter", test_local_adapter),
        ("get_adapter selection", test_get_adapter),
    ]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print("FAIL %s: %s" % (name, exc))
    print("\nRESULT pass=%d fail=%d" % (len(tests) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
