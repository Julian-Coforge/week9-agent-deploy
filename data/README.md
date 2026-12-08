# data

`applications/` holds the three synthetic Week 8 apps, copied in M0 (WEE-5) and frozen. No real applicant data is ever committed.

| File | SHA-256 |
|---|---|
| `app_001_low_risk.json` | `e9581a8a1618ec84c47ed2da9080d310a203d9b54e8d0559f04dd5d31c61c603` |
| `app_002_high_risk.json` | `a7b4a43197a539f7327b3ee24fa360db2ba6c2b9c31c4c061bd2c7b4736acd34` |
| `app_003_borderline.json` | `c78972ce7e1c0473af673dcfd537b4f46be12a60dbbda4f7da27e272be84a73f` |

`docs/test_input.json` is a byte-for-byte copy of `app_003_borderline.json` (PLAN.md D6), so it has the same hash. `tests/unit/data/test_frozen_inputs.py` fails if any of these files change.
