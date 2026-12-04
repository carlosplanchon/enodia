# Samples

Three worked examples of Enodia's whole flow and one simulation, each in a folder of its own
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
- [`sweep_simulation/`](sweep_simulation/README.md): `--sweep busy` against `--sweep all` on
  streets invented by `simulate_sweep.py`, with Enodia's own planner, map and matching. It
  measures a model, not a walk.
