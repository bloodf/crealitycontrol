# Test fixtures

These files are test data only. They are not printer captures made by this project.

| File | Source | License | Changes |
| --- | --- | --- | --- |
| `multi_cfs_sample.json` | [jordyke20/orca-creality-cfs-control](https://github.com/jordyke20/orca-creality-cfs-control) at `4c126ceab5277d2f316dbca22632954756f38c76`, `tests/fixtures/multi_cfs_sample.json` | MIT, copyright 2026 orca-creality-cfs-control contributors, [full text](licenses/orca-creality-cfs-control-MIT.txt) | Reformatted on 2026-12-28. No values changed. |
| `k2pro_box_sample.json` | Same repository and commit, `tests/fixtures/k2pro_box_sample.json` | Same MIT license | Reformatted on 2026-12-28. The redacted `sn` field was removed. |

`tests/test_spools.py` also adapts the Creality Hi `box` reply from [Ruivalim/orca-creality-cfs-sync](https://github.com/Ruivalim/orca-creality-cfs-sync) at `3bf8520a5eeb1ba5e73538cbad9262c35ebc0f71`, `tests/test_creality_cfs_sync.py` lines 61 to 76. MIT, copyright 2026 Rui Valim, [full text](licenses/orca-creality-cfs-sync-MIT.txt). Adapted on 2026-12-28 to the Moonraker query used by Creality Control.

The license texts were checked at each commit above. The upstream code was read, not run.
