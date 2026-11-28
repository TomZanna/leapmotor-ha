# leapmotor-api contract fixtures

These fixtures pin the payload shapes implemented by
[`markoceri/leapmotor-api`](https://github.com/markoceri/leapmotor-api) so the
targeted port in this integration can be checked offline.

- Source: `src/leapmotor_api/models.py`, `tests/test_client.py`, `docs/api.md`
- Version: `0.6.0`
- Retrieved: 2026-11-28

The Python package is **not** a runtime or test dependency. The fixtures are
checked in so CI runs without network access.

## Updating

1. Read the upstream version you are aligning with.
2. Update `contract.json` values and bump `version`/`retrieved`.
3. Run `python -m unittest tests.test_contract_leapmotor_api` (with the test
   dependencies installed).
4. Do not change values without updating the metadata; the contract test
   asserts that `source` and `version` are present.

The `climate_schedule` section only pins the wrapper (`{"controls": [...]}`)
and the documented entry keys. Air-position codes (`0..4`) are **not** part of
the upstream contract and are validated separately on the vehicle.
