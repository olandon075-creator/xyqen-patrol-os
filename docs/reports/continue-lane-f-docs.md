# Continue lane F — docs consistency + decision-package follow-through prep

Date: 2026-12-21 (audit ~13:11–13:15 UTC). No purchases, no
accounts, no robot. SIM/MOCK ONLY; nothing proven on a real Air.
CLAIMS.md / STATUS.md counts not edited (coordinator owns them) —
proposed fixes listed at the end.

## Count authority, re-run this lane

`python3 tools/count_tests.py --check 900` OK at 2026-12-21
13:11 UTC: **900 total** = root 797 + tools 53 + hardware 28 +
bench 22, 0 expected failures, 0 skips. `tools/first_boot.py
--mock` still 12/12 `motion_sent=False`.

889 → 900 delta traced: +11 closing-lane tests in `tools/`
(`test_analyze_first_boot.py` 12 → 19, `test_first_boot.py` → 15;
matches `reports/run-log.md` "closing fixed +11 tests"). Every
doc still quoting 889 as current was stale, not wrong-at-writing.

## Fixed this lane

| File | Fix |
|---|---|
| `README.md` | 889/tools-42 → **900/tools-53**, dated 2026-12-21 13:11 UTC, 889 explained as pre-closing-lane; Files list now names `docs/decisions/`, both cards, `SECURITY-REVIEW.md` |
| `docs/FINAL-REPORT-8H.md` | WS2 correction 889 → 900 (dated, delta explained); "Exact next commands" no longer says "(81 tests)" and now runs `count_tests.py` + all four suites (hardware suite was missing); ranked decisions: backpack $522–683 → ~$569–682 fresh 2026-12-21 (decisions/03, after T0–T5), solar "estimate unsourced" → ~$882+ fresh (decisions/06) |
| `docs/INDEX.md` | Added missing core docs: `CARD-T0-T5.md`, `CARD-T6-T11-DO-NOT-START.md`, `FIRST-BOOT-LOG-SCHEMA.md`, `SECURITY-REVIEW.md`, `decisions/`, `sbom.cdx.json`; reports: `first-boot-analysis.md` (+ proposed diff, synthetic replay), `run-log.md`. CLAIMS row now flags the 889-vs-900 conflict explicitly instead of implying CLAIMS says 900 |
| `hardware/MOUNT-WIRING-NOTES.md` | Tier totals refreshed 2026-12-21: Lean ~360–450, Recommended ~569–682, Full **not quoted** (GPS/AP/XVF3800 still 2026-12-20, unverified). Old 336/522/723 ranges kept as superseded, with the $26-bank cause named |
| `hardware/bom-final.csv` | 8 rows refreshed to 2026-12-21 decision-package prices/links/dates: Pi kit, Anker A1259 $49.99 (www.anker.com URL), Hailo $121.50–144.50, reSpeaker Lite $24.90, BT2-05 $500 + BT2-06 $700 (official shop.unitree.com URL, was blank), fast charger $232–239 (was stale $150–194), solar dock $709/$882 excl. mount (was unsourced $500–900). All rows keep RECHECK/NO_SOURCE/CONFLICTING flags; BT2-06 flag now `RECHECK_BEFORE_ORDER_WRITTEN_FIT_GATE_UNMET`. Remaining 12 rows stay 2026-12-20-flagged, untouched |
| `docs/RUNBOOK-FIRST-BOOT.md` | Tree D backpack $522–683 (2026-12-20) → ~$569–682 fresh 2026-12-21, decisions/03 cited |
| `docs/decisions/01-…` | Quote corrected to Landon's actual "I'll appeove" (was "I'll approve"); approval still not established |
| `docs/decisions/02-…` | Marketing prices (TopSoftware/BookTheBot/Lending Robots) now stale-flagged: seen 2026-12-21, no per-page crawl time recorded |
| `docs/decisions/05-…` | Source flag added: licence/tax/recording items rest on cycle4 research, no primary link re-retrieved in the package; written attorney/broker/City answers are the gate |
| `docs/decisions/README.md` | Crawl-time wording corrected (not every item has one); "recheck same-day, pages age from 2026-12-21" added |
| `docs/ROADMAP-8H.md`, `V0.md`, `docs/ROS2-INTEGRATION.md`, `hardware/HARDWARE-SPEC.md` | In-file stale/historical banners added (previously only INDEX flagged them), each pointing at STATUS/INDEX/DECISIONS + count authority |

## Audited, already consistent (no edit)

- `docs/STATUS.md`: 900 with breakdown, approval-not-established,
  nothing bought/spent, caps 0.6/0.8, adapter refuses — all match
  DECISIONS D-001…D-006 and decisions/01–06 ordering.
- `docs/decisions/01` count (900), `docs/SECURITY-REVIEW.md` §11
  (900 current, 778 labelled historical, ws6 file = 29 ✓),
  `docs/DECISIONS.md` D-006 (no hard total quoted — correct form).
- Per-file counts spot-checked vs `count_tests.py`:
  `test_nav2_bridge.py` 11 ✓, `test_ws6_security.py` 29 ✓,
  `test_patrol_air.py` 8 + `test_patrol_os_v0.py` 21 = v0's 29 ✓.
- Internal Markdown links across the repo all resolve (backtick
  `file:line` refs and `{a,b}` brace paths are the only
  non-literal paths; fixtures they name exist).
- Historical records left unrewritten on purpose: cycle/phase
  reports, `budget-ledger.md`, ROADMAP addendum, FINAL-REPORT
  body (81/81, 187→778 chain) — dated hand formulas, flagged
  historical in INDEX/D-006. Rewriting them would falsify the log.

## Decision packages — price/link stale-flag audit (2026-12-21)

All six are dated 2026-12-21; nothing in them is older than the
crawl ages they disclose. Arithmetic re-checked:

| # | Package | Total check | Stale flags present |
|---|---|---|---|
| 1 | First boot | $0 ✓ | Driver facts crawled ~18–21 d before 2026-12-21, claimed-not-official ✓ |
| 2 | Money lane | Band $325–395/1 h, $449–645/2 h ✓ from sourced rows | Sourced rows crawled ≤1 d; marketing now flagged (this lane); Columbia demand unknown, no local listing found ≠ proof ✓ |
| 3 | Backpack | ~$569–682 ✓ (249.99 + 121.50–144.50 + 99.98 + 24.90 + 20–60 + 30–50 + 10–40 + ~13; excl. tax/shipping/SD); Lean ~360–450 ✓ | Per-row crawl ≤2 d; mount/cables/tags/speaker unsourced-estimate; microSD unpriced/excluded; full-tier GPS/AP stale, no full total quoted ✓ |
| 4 | BT2-06 + charger | $932–939 ✓ (700 + 232/239, before tax/freight/duties) | Crawl ≤2 d; Walmart $600 seller/genuineness unverifiable (no link, correctly); runtime 2–4 h vs 3–5 h conflict kept CLAIMED; **written Air-fit + return gate UNMET** ✓ |
| 5 | Insurance/legal | No total quoted — correct, premium unknown | SLED form revised 2018 + fee schedule thru Jun 2025 flagged; vendor prices pulled 2026-10-02 flagged stale/not-robot; Finlay aggregate cut off/recheck; Unitree commercial terms not retrieved; licence/tax/recording now source-flagged (this lane) ✓ |
| 6 | Solar dock | ~$882 ✓ (352.99 + 529); lean ~$709 ✓; payback ~$0.28/day at assumed $0.20/kWh labelled estimate ✓ | Renogy crawl 10 d; EcoFlow $529 is a **sale to 2026-12-25** — first price in the set to expire; mount/wiring/GFCI unpriced; NREL yields Dec-20, re-verify ✓ |

Cross-package consistency: decisions/README table matches each
package's recommendation and range; STATUS "Next" ordering
(1 → 3–6, 2's paid version after 5) matches; no package
authorises a purchase — each ends in a named Landon approval,
written-confirmation gate, or defer.

## Follow-through prep (no purchases; triggers, not actions)

1. **Decision 1** is the only unblock: Landon's exact-words
   T0–T5 approval (text in decisions/01), present, no code
   motion, no spend. Until then 3–6 stay parked.
2. **Expiry watch:** EcoFlow sale price in decisions/06 ends
   **2026-12-25** — after that the $882 solar total is stale
   until re-priced (defer stands either way). All other package
   prices age from 2026-12-21; recheck same-day before any
   item+amount approval, per decisions/README.
3. **Decision 4 gate:** one email to seller/Unitree (draft text
   in decisions/04) — only at Landon's direction; no written
   Air-fit + return yes = no buy, spare BT2-05 fallback.
4. **Decision 5 gate:** broker + SC attorney outreach drafts
   first, nothing sent without Landon's go (decisions/05);
   triggers only when a paid pitch is about to convert.
5. **Decision 2 trigger:** after T0–T5 + reliable stock tricks,
   Landon picks test price (suggested $350/1 h, $500/2 h) and
   approves the 10–15 pitch list; first qualified yes → #5.
6. **Decision 3 trigger:** T0–T5 pass → Landon names tier +
   ceiling; then same-day link recheck + Hailo variant/case
   stack confirm + off-dog bench build. BOM rows now match the
   package, so the cart check starts from bom-final.csv.

## Proposed fixes for coordinator (CLAIMS/STATUS — not edited here)

1. `docs/CLAIMS.md:5` header: "889 total at 11:30 UTC … tools 42"
   → 900 total, tools 53, dated (13:11 UTC 2026-12-21 or
   coordinator's re-run), 889 noted as pre-closing-lane.
2. `docs/CLAIMS.md:306` WS2 section: "**889 total** = root 797 +
   tools 42 …" → 900/tools 53, and "(test_analyze_first_boot 12)"
   → 19, plus `test_first_boot.py` 15, so the +11 delta is
   explained where the count lives.
3. `docs/CLAIMS.md:119` backpack row: Lean $336–450 /
   Recommended $522–683 / Full $723–904 → Lean ~360–450 /
   Recommended ~569–682 fresh 2026-12-21 (decisions/03), Full
   not quoted until GPS/AP/XVF3800 re-verified.
4. `docs/STATUS.md`: count already 900 — no change needed.
   Optional: Next #3 could cite decisions/03–06 ranges
   (~$569–682 / ~$932–939 gate-unmet) instead of "prices
   rechecked first" alone; left to coordinator to keep STATUS
   one page.
5. Once 1–3 land, INDEX's CLAIMS conflict flag (added this lane)
   can be shortened back to a plain freshness note.

## Notes

- Parallel lanes were editing during this audit
  (`patrol_os/governor.py`, `patrol_os/perception.py` show as
  modified, not by this lane); count re-verified 900 after.
  Coordinator should re-run `tools/count_tests.py` at merge and
  update the dated 900 quotes if it has moved.
- Nothing bought, ordered, or sent. No CLAIMS/STATUS edit made.
