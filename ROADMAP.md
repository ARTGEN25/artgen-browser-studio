# Browser Studio Roadmap

## Current state — Phase B0 (studio split)

- Independent private repo `ARTGEN25/artgen-browser-studio` with CI
  (`.github/workflows/ci.yml`) and live runner workflow
  (`.github/workflows/browser-live.yml`, five-input gateway contract).
- Browser data isolated under Drive `ARTGEN_BROWSER_OS/` + ledger sheet
  `ARTGEN_Browser_Ledger`; Brain exposes only five explicit `browser_*`
  workspace keys (`browser_profiles`, `browser_guidance`, `browser_audits`,
  `browser_exports`, `browser_logs`). `ARTGEN_OS/04_DATA_OUTPUTS` stays at its
  original `7/7` folders.
- Control-plane **7a–7e** live: domain policy + per-profile isolation (`7a`),
  pause/human takeover (`7b`), session modes + stream UI (`7c`), co-pilot
  propose/approve card (`7d`), local audit + single `BROWSER_AUDIT` + browser
  workspace upload (`7e`).
- 3-tier ladder live with runtime site-guidance learning and Tier-3
  `QUOTA_CHECK` (`browser_vision_tier3`) fail-closed gate.
- `Credit_Ledger` in `ARTGEN_Browser_Ledger` (`Browser_Sessions`,
  `Site_Guidance_Index`, `Domain_Policies`, `Credit_Ledger` sheets).
- SaaS adapter layer: `adapters/base.py` contract,
  `adapters/artgen_bridge.py` (Brain workspaces, 4-attempt `ERR_BUSY` retry,
  token masking) and `adapters/local_adapter.py` (filesystem mode).

## Next milestones

### B1 — Browser OS bootstrap verification & observability
- Doctor `--full` verifies `ARTGEN_BROWSER_OS` `5/5` folders,
  `ARTGEN_Browser_Ledger`, and `artgen-browser-studio` clean/main parity.
- Add a read-only `GET` summary of `browser_exports` / recent `Browser_Sessions`
  rows for dashboards without opening Drive directly.
- Cross-check `TASK_RESULT` browser runs against the browser repo rather than
  `artgen-factory` in reconciliation tooling.

### B2 — Site guidance rollout (`sites/*.json`)
- Onboard first-class templates for the highest-volume external sites
  (image/video generators, asset sources) starting from `_template.json`:
  `schema_version`, `selectors`, `action_selectors`, `typical_flow`,
  `known_failure_patterns`, `stats`, plus sensitivity tags
  (`sensitive_actions`, `sensitive_intents`, `sensitive_selectors`).
- Promote stable runtime-learned selectors from profile guidance into reviewed
  static templates via a PR checklist; never commit credentials, cookies, raw
  DOM, or personal data.
- Extend `tests/test_browser_step4.py`/`test_browser_step7.py` schema checks
  for every new site file.

### B3 — Adapter integration inside runtime modules
- Route profile save/restore and audit upload through
  `adapters.get_adapter()` behind a feature flag, keeping `callback.sh` as the
  shell fallback.
- Add a `local` profile mode for developer demos on a plain filesystem.
- Contract tests for a future third adapter (e.g. direct Drive/SaaS backend)
  using the same nine-method interface.

### B4 — Co-Pilot & multi-session UX
- Multi-session dashboard over `Browser_Sessions` with per-session proposal
  cards and consent history.
- Richer highlighted screenshots (bounding boxes) and selectable alternative
  proposals in the co-pilot card.
- Session replay from packed audit tarballs without re-running Chrome.

### B5 — Security / hardening
- Periodic cleanup of expired `browser_profiles/*.enc` with retention policy.
- Independent domain-policy audit tests for internationalized hostnames and
  redirect chains.
- Rotate-runner check: bounded TTL, watchdog, and disk cleanup verified on
  every runner image bump.
