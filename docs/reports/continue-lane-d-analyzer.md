# Lane D — first-boot analyzer hardening

Scope: `tools/analyze_first_boot.py`, `tools/first_boot_schema.py`,
`docs/FIRST-BOOT-LOG-SCHEMA.md`, new regression suite
`tools/test_analyze_first_boot_adversarial.py`.
**All fixtures SYNTHETIC** (the labelled good/thin synthetic logs,
in-memory relabelled copies, hand-crafted malformed lines, made-up
canary strings). No robot contact, no real serial/secret, safety
caps/adapter unchanged. `docs/CLAIMS.md` and `docs/STATUS.md` were
not edited (md5 identical before/after:
CLAIMS `1ef763eb…`, STATUS `1fac1d0e…`).

Method: adversarial probes first (each finding below was
reproduced against the pre-fix code), then fixes, then regression
tests pinning every finding.

## Confirmed findings (pre-fix) and fixes

### Secret leakage
- Scrub missed JSON-quoted labels (`{"password": "…"}`),
  `Authorization: Token …` (redacted the scheme word, leaked the
  credential), URL userinfo without a password
  (`https://<token>@host`), dotted labels (`unitree.aes.key=`),
  JWTs, PEM blocks, prefixed API tokens, base64 blobs, and
  label evasion via zero-width chars / fullwidth Unicode.
  → All covered; scrub now NFKC-normalises, deletes
  zero-width/bidi format chars, replaces control chars
  (newlines/ESC = report/diff/terminal injection), and scrubs
  dict **keys** too. Legit strings pinned unmangled
  (`aes_path=aes_key_stored_0600`, topic names, log filenames,
  `operator-attestation/capture` — two over-redaction bugs found
  by the existing suite + CLI smoke and fixed).
- A crafted key in the pose section was rendered verbatim into
  the report; a container (dict) in an error `message` was
  `str()`-quoted past the scrubber; topic/firmware strings
  could inject fake `[ELIGIBLE]` report lines and forged
  `+ | PROVEN` diff lines via newlines/pipes.
  → Pose rendering is allowlist-only; log-derived scalars render
  via `_s`/`_md` (containers become `<invalid>`, markdown
  escaped, truncated); rendered problems/errors/topics/steps
  are row-capped with a truncation note (20k errors previously
  produced a 2.3 MB report).

### Malformed logs (crashes / silent acceptance)
- `rx_mono_ns = 10**400` crashed with `OverflowError`; 5000-deep
  JSON crashed with `RecursionError` (parser, validator and
  `scrub_record` all recursed); duplicate JSON keys parsed
  last-wins (a line could read `synthetic: true` and parse
  `false`); `NaN`/`Infinity` literals accepted; invalid UTF-8
  silently replacement-mangled; empty log exited 0; missing
  input file trace-backed; unhashable values in scalar fields
  crashed eligibility set-building.
  → Streaming ingest with caps (256 MB log / 16 MB line /
  1M records / 200 kept problems), duplicate-key and
  non-JSON-constant rejection, depth/node caps, strict UTF-8
  (BOM tolerated), empty log is a problem (exit 1), missing
  input is a clean exit 2, `_freeze` distinct-counting.
- Schema accepted unknown keys anywhere (smuggling slot),
  unbounded strings/lists, naive/date-only/epoch/far-future
  `ts_utc`, unbounded monotonic ints.
  → Closed v1 contract: unrecognised keys rejected at every
  level (legacy aliases/`ts` excepted), length caps,
  `rx_mono_ns ≤ 2⁶³−1`, `ts_utc` requires `T` + explicit UTC
  offset + year 2020–2100.

### Timestamp games / splicing
- Sample timestamps were sorted before analysis, so
  out-of-order or duplicate-timestamp captures sorted themselves
  clean; step wall/monotonic clocks could run backwards;
  sections/envelope facts could change value mid-log;
  measurements could contradict sections/envelope/legacy
  aliases (e.g. T4 width 640 vs camera section 1280) with every
  claim still eligible; a passing T0–T5 with **empty
  measurements** promoted all 7 claims.
  → All are eligibility blockers now: per-topic file-order and
  duplicate-ts checks, step clock monotonicity + T0–T5
  wall/monotonic span agreement (1 h tolerance), section/
  envelope facts may appear but never change, measurement ↔
  section ↔ envelope ↔ legacy conflict checks, full typed
  runbook `log_fields` required on a pass
  (`STEP_LOG_FIELDS` in schema, sync-tested against
  `first_boot.STEPS`), and pass criteria contradicted by the
  step's own measurements (WAN not blocked, disconnects,
  battery ≤50%, AES required-but-not-stored, …) block.

### Latency distributions / claim evidence
- The thin synthetic log relabelled as real still promoted
  5/7 claims (appearance p95 1.4 s, voxel 2 Hz, camera 10 fps);
  burst-then-idle voxel samples averaged 7.00 Hz and promoted;
  two samples promoted camera+voxel rates; mixed 720p/4K
  sample sizes promoted "720p15" by majority vote; 5 s camera
  latency, appearance p95 = 0, clearing 9 s / ghost 99 s all
  promoted; pose claim promoted on 2 samples over 0.2 s;
  not-raw-cloud promoted on an attested topic string with zero
  samples; AP IP / AES path could come from sample records
  while the T2/T1 records attested something else; AES claim
  promoted on fw 1.0.0; attested sections could be cited from
  an `error` record.
  → Per-claim evidence gates on top of global blockers, cited
  line = the attesting step record: IP on T2 two ways; AES on
  T1 + measurements + fw ≥1.1.15; camera unanimous sizes,
  latency p95 ≤1 s; sample-derived rates need ≥30 samples over
  ≥5 s with median gap consistent with the rate (attested-only
  guided path still counts, but present-but-weak samples cannot
  be laundered by attestation); voxel appearance ∈ (0, 1.0] s,
  clearing ≤2 s, ghost ≤5 s, zero gaps over the 500 ms
  staleness stop; not-raw-cloud needs actual voxel samples;
  pose ≥20 robot_pose samples over ≥5 s, drift <0.10 m/5°.
  Clearing/ghost/appearance-zero also join the TOO THIN verdict.
- Pose drift merged `robot_pose` + `sportmodestate` samples
  (different frames) and unwrapped yaw with a while-loop
  (schema-legal ±10000 rad yaw = per-sample DoS).
  → Single-topic drift (lidar pose preferred), O(1)
  `math.remainder` unwrap.

### Propose-only guarantee
- Outputs could write `docs/STATUS.md`; CLAIMS/input/alias
  protection was check-then-open by path (swap-after-check
  race), and truncation happened on open.
  → STATUS protected alongside CLAIMS and the input log;
  outputs are opened **without truncation**, every opened fd's
  inode is checked against protected/input/other outputs, and
  only then truncated+written. Symlink to an ordinary file
  still works; hardlink/symlink to a ledger is refused before
  any byte changes (pinned by test, ledger hashes verified).

## Verification
- New suite: 27 adversarial tests, all synthetic.
- Full tools suite: **80 tests OK** (53 pre-existing + 27 new),
  `python3 -m unittest discover -s tools -p 'test_*.py'`.
  One pre-existing scrub test initially failed on base64
  over-redaction; fixed in the scrubber, not the test.
- CLI smoke on the synthetic good fixture: SYNTHETIC banner,
  0/7 eligible, report+diff+replay written to temp paths,
  CLAIMS/STATUS hashes unchanged.

## Residuals / deliberate trade-offs
- **Authenticity unchanged:** schema v1 has no signature/hash
  chain; ELIGIBLE still means "if the log is genuine" (caveat
  printed in report+diff). A fully fabricated, internally
  consistent log still promotes — provenance is out-of-band.
- Attested-only (guided, no samples) camera/voxel/IP/WebRTC/AES
  claims remain eligible by design: operator attestation is the
  T0–T5 evidence model. Sample-only claims (not-raw-cloud,
  pose) now require samples.
- Per-claim gating: a T5 latency failure blocks the voxel
  claim, not unrelated IP/WebRTC/AES claims from the same log.
- Conservative blockers may false-positive a real log (section
  value legitimately updated mid-capture, duplicate sample
  timestamps from a coarse clock, unknown extra field from a
  newer capture tool). Effect is "no promotion, human reviews",
  never a false PROVEN. Schema extensions need a version bump.
- Scrubbing is pattern-based: an unlabelled short secret, a
  secret split across fields, or data steganographically encoded
  in voxel points cannot be detected. Over-redaction of long
  mixed-class tokens in notes remains possible and acceptable.
- Ingest caps truncate hostile/oversized logs into a blocked
  analysis rather than analysing them fully.
