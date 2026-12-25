# Samples

## Dolores datasets

| Dataset | Sweep | Scans | Access points | Reference |
| --- | --- | ---: | ---: | --- |
| [dolores-20260922-01](dolores/manifest.json) | all | 530 | 652 | 39 button marks |
| [dolores-20261203-01](dolores_busy/manifest.json) | busy | 2,575 | 719 | 39 button marks |
| [dolores-20261223-01](dolores_gps/manifest.json) | busy | 1,783 | 781 | GPS and 51 GPS-derived crossings |

The original capture and processing builds are unknown. From the repository root, run
`uv run enodia --dataset-list samples` and `uv run enodia --dataset-verify samples/dolores_gps`.
[How to create and revise a dataset](../docs/datasets.md).

A manifest covers every file of its folder. After changing any of them, raise the version of that
outing in `migrate_dolores.py` and run `uv run python samples/migrate_dolores.py`.

## Worked examples

Four worked examples of Enodia's whole flow and one simulation, each in a folder of its own
with the commands that regenerate every file in it, and `tests/test_samples.py` holding each file
to what those commands produce.

- [`synthetic_montevideo/`](synthetic_montevideo/README.md): real corners and street geometry of
  Avenida Rivera in Montevideo, and radios invented by `make_rivera.py`. It demonstrates the
  workflow, not measured accuracy.
- [`dolores/`](dolores/README.md): a real outing, walked in Dolores on 2026-09-22, with the
  networks pseudonymised by `--export-public --keep-places --keep-time`.
- [`dolores_busy/`](dolores_busy/README.md): the same corners of Dolores walked again on
  2026-12-03 with `--sweep busy` and a scan a second, pseudonymised the same way and with the same
  key.
- [`dolores_gps/`](dolores_gps/README.md): the same neighbourhood on 2026-12-23 with a phone's GPS
  beside the scans, pseudonymised the same way and with the same key, and measured against that GPS.
- [`sweep_simulation/`](sweep_simulation/README.md): `--sweep busy` against `--sweep all` on
  streets invented by `simulate_sweep.py`, with Enodia's own planner, map and matching. It
  measures a model, not a walk.
