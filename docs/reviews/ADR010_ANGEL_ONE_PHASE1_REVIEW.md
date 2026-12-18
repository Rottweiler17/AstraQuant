# ADR-010 Phase 1 Review — Read-only Angel One Candle Adapter

Date: 2026-12-18 | Scope: `backend/app/ingestion/angel_one.py`, `backend/app/ingestion/angel_one_cli.py`, `backend/app/core/logging.py` (redaction), `backend/app/ingestion/pipeline.py` (source notes), `tests/test_angel_one_adapter.py` | Reviewers: security, market-data and Principal Architect roles (read-only subagent), under DEC-2026-12-17-DEL.

## Round 1 — verdict CONDITIONAL
| ID | Sev | Finding | Resolution |
|---|---|---|---|
| AO-01 | MAJOR | Logging filter rendered the message itself; a bad dict format raised KeyError into the caller, and dict args were no longer masked by key. | Mapping args (and mappings inside tuple args) masked by key before rendering; any rendering error falls back to the template. Tests added. |
| AO-02 | MAJOR | Key=value redaction missed Python dict reprs (single quotes). | Separator pattern accepts `'` or `"`; mapping args masked by key. Test logs a headers dict. |
| AO-03 | MAJOR | ADR-010 gap check not implemented. | In-session gaps (same IST day) stored as `MISSING_BARS` quality events. Session open/close gaps deferred to phase 1b (needs the NSE calendar); ADR note 5. |
| AO-04 | MAJOR | Revisions only printed. | Each differing bar stored as a `BAR_REVISED` quality event under the new batch; stored bar kept. Test added. |
| AO-05 | MINOR | Guard checked parsed parts, not the URL sent. | Guard also requires `url == https://<host><path>`; uppercase host/scheme, empty `?`/`#`, leading space, tab, `//`, `%2F` refusal tests added. |
| AO-06 | MINOR | Only URLError wrapped. | OSError, HTTPException and ValueError wrapped as fixed-text `NETWORK_ERROR`. Test added. |
| AO-07 | MINOR | Gate ignored the date window and ADR-010 flags; no approval time. | `_require_approved` rebuilds the domain entitlement and calls `require_active_approved`; ADR-010 §5 permissions checked in the gate and in `approve`; approval time stamped into `agreement_reference`. Tests for tampered flags and expiry. |
| AO-08 | MINOR | ONE_DAY requested 09:00-15:30 only. | `session_window`: 00:00-23:59 for ONE_DAY. Daily label rule goes into the phase 1b declarations file. |
| AO-09 | MINOR | Logout failure could mask the fetch error. | Logout errors become a warning line; the original error propagates. Test added. |
| AO-10 | MINOR | Source row labelled "Local verified file source." | Non-synthetic sources now labelled `External source (<provider>); see entitlement.` |
| AO-11 | MINOR | ADR status still Proposed. | Status Accepted (DEC-2026-12-18-ADR10); implementation notes 1-9 record deviations. |
| AO-12 | NIT | Import test ignored relative imports; missing tests. | Relative imports now fail the test; tests added (84 total). |
| AO-13 | NIT | 15m/1h/1d day limits unsourced. | Marked UNVERIFIED in ADR note 4. |

Checked correct in round 1: four-request allowlist, redirects refused, no SDK, source scan, import boundary, SecretStr credentials outside global Settings, hidden PIN/TOTP never stored, fixed-text errors, +05:30 to UTC, exact paise, integer volume, duplicates refused, contiguous chunking, contract mapping by canonical symbol.

## Round 2 (Principal Architect) — verdict APPROVED
AO-01..AO-13 verified in code (probes against the transport guard and the logging filter). Two new MINOR findings, fixed the same day:
| ID | Sev | Finding | Resolution |
|---|---|---|---|
| AO-14 | MINOR | With the plain-text log format, non-string messages and exception tracebacks were not redacted (pre-existing; the JSON formatter was safe). | Filter redacts `str(msg)` for non-string messages and stores a redacted `exc_text`. Test added. |
| AO-15 | MINOR | Re-fetching a window merged into an existing `MISSING_BARS` event and could reopen a resolved gap. | Gap event inserted only when missing; a resolved gap is never reopened. Test added. |

Also found while fixing AO-14: alembic's `fileConfig` in migration tests disables existing loggers, so the redaction tests now re-enable their test logger (otherwise they could pass on empty output).

## Checks after fixes (container)
- `pytest tests/test_angel_one_adapter.py`: 86 passed. Full suite: 1380 passed, 1 existing warning.
- `ruff check .` clean; `mypy backend` clean (81 files).
