# ARTGEN Browser Studio

Private, standalone runtime for the ARTGEN Browser Co-Pilot. Browser sessions
run a visible Chrome on a GitHub Actions runner (`ubuntu-latest`, virtual
display `:99`), expose a CDP screencast UI to a human, drive Chrome through
Playwright MCP, and persist all browser-owned data under
`ARTGEN_BROWSER_OS/` instead of mixing with `ARTGEN_OS`.

This repo is the fourth studio in the ARTGEN split:

| Studio | Repo | Role |
|---|---|---|
| Central Bridge | `ARTGEN25/artgen-ops` (`workspace-bridge` Brain + `artgen-gateway`) | control plane, ledger, dispatch, status |
| Coding Studio | `ARTGEN25/artgen-factory` | generic build/runner workflows |
| Video Studio | `ARTGEN25/artgen-video-studio` | video pipelines |
| **Browser Studio** | **`ARTGEN25/artgen-browser-studio`** | **browser sessions, control plane, stream UI** |

## Repository layout

```
src/                 browser modules + runner shell scripts
  control_plane.py   loopback control plane (127.0.0.1:6081)
  domain_policy.py   per-profile domain sandbox (7a)
  cp_ladder.py       3-tier action execution ladder
  cp_ledger.py       Credit_Ledger client
  site_guidance.py   static + runtime per-site guidance
  vision_fallback.py Tier-2 text / Tier-3 vision quota gate
  chrome_ui.py       CDP screencast stream server (127.0.0.1:6080)
  browser_boot.sh / browser_save.sh / supervisor.sh / watchdog.sh / ...
web/                 stream UI (index.html, stream.js)
adapters/            SaaS adapter contract + Brain/local implementations
skills/browser-agent/ opencode skill, context docs, system prompts
sites/               static per-site guidance templates (*.json)
tests/               deterministic mocked test suites (no Chrome/network)
.github/workflows/   ci.yml + browser-live.yml (5-input gateway contract)
```

## Control plane (7a–7e)

- **7a — Domain policy & profile isolation**: `domain_policy.py` allows
  `http(s)`/`about:blank`, blocks `file:`/`chrome:`/`javascript:`/`data:`, and
  persists per-profile allowlist + visited domains under `/tmp/artgen_domain_policy`.
- **7b — Pause / human takeover**: `POST /cp/pause` and `POST /cp/resume` with
  the `x-artgen-cp-token` header switch between `RUNNING`, `PAUSED_HARD` and
  `HUMAN_TAKEOVER`. While paused, every `POST /cp/action` returns HTTP `423`
  with `code=CP_PAUSED`. Resume can optionally trust the current domain and
  fires a live `BROWSER_RESUME_SNAPSHOT` event.
- **7c — Session modes & stream UI**: `session_mode` is `autonomous`
  (default), `co-pilot`, or `manual`. `chrome_ui.py` streams JPEG frames over
  WebSocket plus the token-gated HTML UI in `web/`; the UI badge echoes
  `session_mode` and pause state.
- **7d — Co-Pilot propose/approve**: in `co-pilot` mode, sensitive actions
  (`submit`, payment/delete/publish/auth/personal-data intents or selectors)
  are held as `202 COPILOT_PROPOSAL_PENDING`; the stream UI shows a proposal
  card with a highlighted screenshot and Approve/Reject buttons
  (`/cp_proposal`, `/cp_proposal_shot`, `/cp_proposal_decide`). Decisions are
  audited as `PROPOSAL_CREATED -> PROPOSAL_APPROVED -> PROPOSAL_EXECUTED` or
  `PROPOSAL_REJECTED`.
- **7e — Local audit & single report**: every action appends to
  `/tmp/browser_audit_<task>/audit.jsonl` with no per-action Brain POSTs.
  Cleanup packs one `<task>_browser_audit.tar.gz`, uploads it to the
  `browser_audits` workspace (`ARTGEN_BROWSER_OS/03_AUDITS`), and posts one
  `BROWSER_AUDIT` summary event. Gateways and Brain log browser sessions in
  `Browser_Sessions` / `05_LOGS`.

## Action execution ladder (3 tiers)

1. **Tier 1 — DOM/CDP direct** using known selectors from `sites/*.json` and
   runtime-learned per-profile guidance. Zero model/quota cost.
2. **Tier 2 — DOM text fallback** using `FAST_MODEL` only (no screenshot, no
   strong quota). Learns the winning selector for the next Tier-1 hit.
3. **Tier 3 — Vision fallback** only after Tier 1 and Tier 2 both fail, and
   only after Brain `QUOTA_CHECK` allows `stage='browser_vision_tier3'`.
   Denied -> `{ok:false, code:'VISION_QUOTA_EXHAUSTED'}` with no screenshot and
   no vision model call.

## Credit Ledger

`Credit_Ledger` lives in `ARTGEN_Browser_Ledger` with columns
`Site_Name, Quota_Period, Quota_Limit, Quota_Used, Last_Reset_At,
Last_Used_At, Status`. `cp_ledger.py` reads `credit_ledger` via Brain GET and
writes `CREDIT_LEDGER_UPSERT` / `CREDIT_LEDGER_USE` through `src/callback.sh`
(4 attempts on transient/`ERR_BUSY`, token masking). Local tests use
`CP_LEDGER_BACKEND_FILE`.

## Site guidance templates (`sites/*.json`)

Static defaults live in `sites/` (`_template.json`, `generic.json`, plus
per-site files as they are onboarded). Runtime learning writes bounded,
secret-free JSON to `<profile>/site_guidance/<site>.json` (0600, atomic), so
it travels with the encrypted Chrome profile save/restore. See `ROADMAP.md`
for the site rollout and schema roadmap.

## SaaS adapter contract

`adapters/base.py` defines `BrowserAdapter` with the nine methods every
backend must provide:

```python
upload_profile(profile_name, path, remote_name=None)
download_profile(profile_name, dest, remote_name=None)
upload_audit(task_id, path, remote_name=None)
emit_session_ready(payload)
emit_pause_resume(event_type, payload=None)
emit_audit(payload)
emit_closed(payload)
consume_credit(site_name, amount=1)
quota_check(stage, payload=None)
```

Five browser workspace keys are isolated from `ARTGEN_OS`:

| Workspace key | `ARTGEN_BROWSER_OS` folder |
|---|---|
| `browser_profiles` | `01_PROFILES` |
| `browser_guidance` | `02_GUIDANCE` |
| `browser_audits` | `03_AUDITS` |
| `browser_exports` | `04_EXPORTS` |
| `browser_logs` | `05_LOGS` |

- **`adapters/artgen_bridge.py`** — production. Talks to Apps Script Brain via
  `APPS_SCRIPT_URL`/`APPS_SCRIPT_TOKEN`, uses the browser workspace endpoints
  (`REQUEST_DRIVE_URL`, `REGISTER_ARTIFACT`, resumable PUT, chunked
  `download_asset_chunk`), retries 4 attempts (`3s -> 7s -> 15s`) on network,
  429/5xx, or `retryable`/`ERR_BUSY`, and scrubs tokens/URLs from diagnostics.
- **`adapters/local_adapter.py`** — filesystem mode under
  `$BROWSER_LOCAL_ROOT` (default `~/.artgen_browser_os`) with the same folder
  layout, `05_LOGS/events.jsonl`, `credit_ledger.json` and `quota_state.json`.
- `adapters.get_adapter()` selects `bridge` when Apps Script env is present,
  else `local` (or explicit `BROWSER_ADAPTER=bridge|local`).

## Workflow contract

`.github/workflows/browser-live.yml` exposes exactly five dispatch inputs and
is routed by the gateway for mode `BROWSER_LIVE`:

```yaml
task_id, prompt, profile_name, session_mode, allowed_domains
```

Session events posted to the Brain: `SESSION_READY`, `SESSION_PAUSED`,
`SESSION_RESUMED`, `BROWSER_RESUME_SNAPSHOT`, `LADDER_TIER`, `BROWSER_AUDIT`,
`SESSION_CLOSED`, `TASK_RESULT`. Secrets required in this repo:
`APPS_SCRIPT_URL`, `APPS_SCRIPT_TOKEN`, `GEMINI_API_KEY`, `ARTGEN_PAT`.

## Local checks

```bash
for f in src/*.sh; do bash -n "$f"; done
python3 -m py_compile src/*.py adapters/*.py tests/*.py
node --check web/stream.js
for f in tests/test_browser_step*.py tests/test_adapters.py; do python3 "$f"; done
```
