# First-boot log schema v1

Contract between `tools/first_boot.py` (writer; mock/guided logger,
never sends robot commands) and `tools/analyze_first_boot.py`
(ingest → `docs/reports/first-boot-analysis.md` + proposed CLAIMS
diff). Code source of truth: `tools/first_boot_schema.py`
(`python3 tools/first_boot.py --schema` prints it as JSON).
Measurement design: `docs/research/t0-t5-measurement-protocol.md`;
step definitions: `docs/RUNBOOK-FIRST-BOOT.md`.

## Format

JSONL, one record per line. Record types: `step_result` (T0–T11
attestation), `sample` (one read-only stream observation),
`session_header`, `error`. Every record carries the full common
envelope below; `null` means **not measured** — never fill an
expected/claimed number in as if measured.

## Common envelope (every record)

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `record_type` | see above |
| `ts_utc` | ISO-8601 wall clock (labelling only) |
| `rx_mono_ns` | host monotonic ns; **all intervals/rates/jitter from this**, never wall clock. Required int on `sample` |
| `session_id` | string, one per boot session |
| `source` | `mock-simulation` \| `operator-attestation` \| `capture` \| `SYNTHETIC-fixture` |
| `synthetic` | bool; must be `true` for mock/fixture data. Analyzer refuses CLAIMS promotion from synthetic logs |
| `motion_sent` | always `false` (logger/capture never drives) |
| `firmware` | string, `"unknown"` if unrecorded |
| `serial_hash` | `"sha256:<16 hex>"` or null. **Raw serial is never logged** (`--serial` is hashed at write and dropped) |
| `observed_ip` | actual robot IP observed (T2), or null — log actual, don't assume 192.168.12.1 |
| `driver_version` | string or null |
| `handshake` | `{path: ap\|sta-l\|remote\|unknown, aes_path: not_required_fw_lt_1.1.15\|aes_key_stored_0600\|aes_required_missing\|unknown, con_notify_ms, offer_ms, ice_ms, dtls_ms, validation_ms, connect_seconds, busy_error}` (numbers or null) |
| `topics` | `[{topic, rate_hz, sample_count, first_rx_mono_ns, last_rx_mono_ns, gap_p50_ms, gap_p95_ms, gap_p99_ms, gap_max_ms, payload_bytes_p50/p95/max}]` — attested summaries; sample records are the measured source |
| `camera` | `{width, height, fps_measured, frame_count, codec, latency_ms_p50/p95/max}` |
| `voxel` | `{topic, rate_hz, frame_count, payload_bytes_p50/p95/max, point_count_p50/p95, appearance_p95_s, clearing_p95_s, ghost_max_s, traffic_saving}` |
| `pose` | `{topics: [...], stationary_drift_m/deg, duration_s, continuity_ok, second_mark_delta_m, second_mark_tape_m, moving_drift_m/deg, moving_drift_status}` |
| `errors` | `[{step, code, message}]`, messages scrubbed |

`step_result` adds `step` (`Tn`), `title`, `mode`,
`result` (`pass|fail|abort|blocked`), `note` (scrubbed),
`measurements` (the step's runbook log fields, typed: bools/numbers
parsed, strings scrubbed), plus legacy top-level log fields and
`ts` for pre-schema readers.

`sample` adds `topic`, `payload_bytes`, `point_count`,
`pose_xyz_yaw` (`[x,y,z,yaw]`), `width`, `height`, `latency_ms`,
`battery_pct`, `voxel_points` (`[[x,y,z],...]`, only if actually
captured — replay path omits rather than invents). Canonical topics:
`rt/sportmodestate`, `rt/utlidar/robot_pose`,
`rt/utlidar/voxel_map`, `camera`. Unknown topics are logged and
analysed generically.

## Secrets (enforced at write, re-checked at ingest)

- Forbidden keys anywhere, nested included, matched by key
  **component** (split on `_`/`-`/camelCase): any key containing
  `password/passwd/pwd/psk/token/secret/credential(s)/
  authorization/cookie/auth/key/private/serial/session` —
  e.g. `unitree_aes_128_key`, `my_password_value`, `apiKey` —
  except the legitimate `serial_hash`, `session_id`, `aes_path`,
  `aes_required`, `aes_stored_0600`. `write_log()` refuses the
  whole log rather than write a leak.
- Every string is scrubbed for secret-looking tokens before
  writing: env-style labels (`UNITREE_AES_128_KEY=…`,
  `x-api-key: …`, `unitree.aes.key=…`), JSON-quoted labels
  (`{"password": "…"}`), prose forms (`password is <value>`),
  `Authorization:` with any scheme, URL userinfo (with or
  without a password), JWTs, PEM private-key blocks, prefixed
  API tokens, ≥32-hex and long mixed-class base64 blobs.
  Scrubbing first NFKC-normalises and deletes zero-width/bidi
  format chars (label-evasion) and replaces control chars
  including newlines/ESC (report/diff/terminal injection), and
  applies to dict keys as well as values. Over-redaction of
  notes is acceptable. Validation messages name fields only,
  never record values.
- Schema v1 is a **closed contract**: unrecognised keys are
  rejected at every level (top, handshake, topics, sections,
  errors, measurements — legacy top-level measurement aliases
  and `ts` excepted). String/list lengths, nesting depth (≤32)
  and `rx_mono_ns` (≤2⁶³−1) are capped; `ts_utc` must be
  ISO-8601 with `T` separator, explicit UTC offset and a sane
  year (2020–2100). Extensions require a schema-version bump.
- AES key / account password / Wi-Fi PSK live only in `secret.env`
  (0600) per runbook T1 — never in this log, chat, or screenshots.

## Analyzer rules (`tools/analyze_first_boot.py`)

```bash
python3 tools/analyze_first_boot.py first-boot-YYYYMMDD.jsonl \
    [--report docs/reports/first-boot-analysis.md] \
    [--claims-diff docs/reports/first-boot-claims-proposed.diff] \
    [--replay-out replay.jsonl]
```

- Per-topic measured rate, gap p50/p95/p99/max, jitter (gap sd),
  payload/point stats from `rx_mono_ns`; camera fps/size/latency;
  voxel rate/payload/appearance; pose stationary drift from samples.
- Stop margin recomputed vs assumed placeholders
  (`patrol_os/obstacle.py`: sensor 0.30 s, command 0.21 s, brake
  0.5 m/s², base 0.30 m) at 0.2 and 0.6 m/s. Measured sensor
  latency = appearance p95 (gap p95 only as labelled lower-bound
  proxy). It may **raise** `sensor_latency_s`, never shrink stop
  distance on sensor data alone; command/brake stay assumed until
  T7. Verdict `TOO THIN` if measured > assumed, appearance p95
  > 1.0 s, or voxel gaps exceed the 500 ms staleness stop;
  `INSUFFICIENT DATA` if no measured latency exists.
- **CLAIMS: propose, never apply.** A CLAIMED → PROVEN proposal is
  eligible only with a cited proving log line **and** no
  eligibility blockers: single `session_id`, single `firmware`,
  single `serial_hash` across the whole log; T0–T5 exactly once
  each, in order, all passing, each carrying its full typed
  runbook `log_fields` (a pass without measurements promotes
  nothing) and not contradicted by them (e.g. `wan_blocked`
  false, disconnects recorded); non-synthetic operator/capture
  source; zero schema problems. Splice/conflict checks: envelope
  facts and camera/voxel/pose sections may appear (null →
  value) but never take two different real values; measurements
  must agree with sections, envelope and legacy aliases; step
  wall/monotonic clocks must not run backwards and their T0–T5
  spans must roughly agree; per-topic sample `rx_mono_ns` must
  be in file order with no duplicates. On top of the global
  blockers each claim has an evidence gate, and the cited line
  is the step record that attested the fact: AP IP on the T2
  record two ways; AES on the T1 record with fw ≥1.1.15;
  camera 720p15 with unanimous sample sizes, latency p95
  ≤1 s, and — when samples exist — ≥30 samples over ≥5 s with
  a median gap consistent with the rate (burst averages fail;
  attested-only guided logs still count); voxel ~7 Hz likewise,
  plus appearance p95 in (0, 1.0] s, clearing ≤2 s, ghost
  ≤5 s, no gaps over the 500 ms staleness stop; the
  not-raw-cloud claim needs actual voxel samples; pose needs
  ≥20 `rt/utlidar/robot_pose` samples over ≥5 s with drift
  <0.10 m/5°. Malformed input (duplicate JSON keys,
  NaN/Infinity, deep nesting, oversized lines/records, invalid
  UTF-8) is reported as log problems under ingest caps, never
  a crash. The tool refuses to write `docs/CLAIMS.md`,
  `docs/STATUS.md` or its input log — by path spelling, symlink
  or hardlink, re-checked on the opened fd's inode before any
  truncation so a swapped path cannot redirect the write — and
  refuses output paths that alias each other. A human reviews
  the `.diff` and edits by hand.
- **Untampered-log caveat:** schema v1 has no signature or hash
  chain, so the analyzer cannot prove a log is untampered or
  authentic. ELIGIBLE means the cited lines satisfy every check
  *if* the log is genuine; confirm provenance (operator,
  session, file hash) out-of-band before applying a proposal.
  The caveat is printed in both the report and the diff.
- `--replay-out` writes `ReplayAdapter`-compatible JSONL
  (`{t, pose, battery, voxels}`) from samples, `_synthetic` labelled;
  fields absent in the log stay absent.

## Synthetic fixtures

`tools/fixtures/first_boot_synthetic_{good,thin}.jsonl`, generated
deterministically by `tools/make_synthetic_fixtures.py`. Every
record is `SYNTHETIC-fixture`/`synthetic: true` with invented
firmware/serial/IP/rates. `good`: 7 Hz voxel, appearance p95 0.25 s
(margin holds, placeholder not shrunk). `thin`: 2 Hz voxel,
appearance p95 1.4 s (verdict TOO THIN). They prove the ingest path
only — nothing about a real Air.
