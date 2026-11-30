# Charging controls

The integration exposes the charging plan through native Home Assistant
entities. The vehicle PIN is required for writes. Unsupported commands are
reported as Home Assistant errors instead of being hidden or silently ignored.

## Entities

| Entity | T03 | Other EU models | Purpose |
|---|---|---|---|
| `number.<vehicle>_charge_limit` | yes | yes | Target state of charge |
| `switch.<vehicle>_charging` | yes | yes | Start or stop the current charging session |
| `switch.<vehicle>_charging_schedule` | yes | yes | Enable or disable the vehicle schedule |
| `switch.<vehicle>_healthy_charging` | yes | yes | Vehicle healthy-charging mode |
| `time.<vehicle>_charging_schedule_start_time` | yes | yes | Schedule start/departure time |
| `time.<vehicle>_charging_schedule_end_time` | no | yes | Schedule end time |
| `select.<vehicle>_charging_schedule_mode` | no | yes | `once` or `repeat` |
| `select.<vehicle>_charging_schedule_days` | no | yes | `once`, `daily`, `weekdays`, `weekends` |
| `binary_sensor.<vehicle>_charging_plan_complete` | yes | yes | Whether the model-specific fields are present |
| `sensor.<vehicle>_charging_planned_cycles` | yes | yes | Raw cycle mask for diagnostics |

The T03 app only exposes an on/off switch and a departure time. Its end-time,
recurrence and weekday entities are not created; obsolete registry entries from
older releases are removed. Other models keep the full plan.

## Services

### Set a charge limit

```yaml
action: leapmotor.set_charge_limit
data:
  entity_id: number.c10_charge_limit
  charge_limit_percent: 85
```

On the T03 this command is only sent during an active charging session, because
the observed cloud/app contract only refreshes and applies the setting around a
charging session. Outside a session the service raises an explicit error
instead of pretending the value was applied.

### Start or stop charging

```yaml
action: leapmotor.start_charging
data:
  entity_id: switch.c10_charging
```

```yaml
action: leapmotor.stop_charging
data:
  entity_id: switch.c10_charging
```

### Set a one-off schedule

```yaml
action: leapmotor.set_charging_schedule
data:
  entity_id: switch.c10_charging_schedule
  enabled: true
  soc_limit: 80
  start_time: "23:00"
  end_time: "07:00"
  mode: once
```

### Set a recurring schedule

```yaml
action: leapmotor.set_charging_schedule
data:
  entity_id: switch.c10_charging_schedule
  enabled: true
  soc_limit: 90
  start_time: "22:30"
  end_time: "06:30"
  mode: repeat
  days: [1, 2, 3, 4, 5]
```

`days` uses Monday=1 through Sunday=7. `cycles` accepts a raw mask for
diagnostics and must not be combined with `days`.

`once` (or `days: []`) means a one-off schedule and sets `circulation=0`.
Selected weekdays mean a recurring schedule and set `circulation=1`; an explicit
`mode` always wins. If `days` is omitted, the current cycle mask is preserved.

On the T03 only `enabled`, `soc_limit` (diagnostic escape hatch) and
`start_time` are accepted. Passing `end_time`, `mode`, `days`, `cycles` or
`recharge` raises a clear error.

`enabled` is optional: omit it to change only the start time or the limit.
At least one field is required.

### Healthy charging

```yaml
action: leapmotor.set_healthy_charging
data:
  entity_id: switch.c10_healthy_charging
  enabled: true
```

This is the vehicle health-charging flag (cmdId 480). It is not a general AC
charging-power limit.

## Write safety

- The current plan is read from the dedicated `getAppointment` endpoint
  (cmdId 190), which is authoritative for `chargeEnable` and `starttime`.
  Vehicle status (`config.3` or the flat T03 named fields) is only a fallback
  when the appointment response is absent, and only for non-state fields when
  it is partial. A stale `isEnable=1` in status can therefore never re-enable a
  schedule that the appointment endpoint reports as disabled.
- Fields that are not supplied by the user are preserved.
- A missing unchanged field no longer blocks the write. It is filled with the
  documented cloud default and reported in
  `charging_plan_defaulted_fields`:

  | Field | Fallback |
  |---|---|
  | `starttime` | `00:00` |
  | `endtime` | `08:00` |
  | `cycles` | `1,2,3,4,5,6,7` |
  | `chargeEnable` | `0` |
  | `circulation` | `0` |
  | `recharge` | `0` |
  | `chargesoc` | `100` (only when the current value is absent) |

  This matches the verified behaviour of
  [`markoceri/leapmotor-api` 0.6.0](https://github.com/markoceri/leapmotor-api)
  (its issue #18) and the pre-0.7.3 behaviour owners reported working on T03.
- `leapmotor.start_charging` and `leapmotor.stop_charging` use cmdId 193.
- `leapmotor.set_healthy_charging` uses cmdId 480.
- `leapmotor.set_charging_schedule` uses cmdId 190.

### Disabled-plan neutralization (T03)

The T03 pauses an active charge when it receives a future `starttime`, even
with `chargeEnable=0`. Limit and schedule writes therefore match the official
app while the plan is disabled: `chargeEnable` stays `0` and `starttime` is
sent as `now - 1 minute` (clamped to `00:00` at midnight). This write matrix is
used:

| Current state | Write | Result |
|---|---|---|
| enabled | any schedule field / limit | preserve `chargeEnable=1` and the start time |
| disabled | any schedule field / limit | keep `chargeEnable=0`, neutralize start |
| unknown, charging | limit only | send `chargeEnable=0`, neutralize start |
| unknown, not charging | limit only | assume off, keep `chargeEnable=0`, neutralize start |
| unknown | schedule write without `enabled` | reject until the state is explicit |

The user's desired start time is kept in
`.storage/leapmotor.charging_schedule.<entry_id>` instead of the cloud payload.
The start-time entity shows it while the plan is disabled, and enabling the
schedule (`switch` or `set_charging_schedule(enabled=true)`) restores it.
A future start is never sent while disabled. If a limit write happens during an
active charge and the car subsequently stops charging with the cable still
connected, the charge-limit number exposes
`charge_limit_write_paused_charge: true`; the integration does **not** resume
the charge automatically.

## State readback

- `charging_plan_source` reports `appointment_190`, `config_3` or
  `named_status` (or `unknown` when neither response has plan data).
- `charging_plan_enabled_source` reports where `chargeEnable` came from;
  `unknown` means no source supplied it and the integration will not treat the
  plan as enabled.
- The start-time entity exposes `desired_start` (the remembered local value)
  and `effective_start` (what the cloud reports). While the plan is disabled it
  shows `desired_start`; after midnight neutralization the cloud value may be
  `00:00`.
- `charging_plan_complete` and `charging_plan_missing_fields` use the
  model-specific field set: T03 requires enable, chargesoc and start time;
  other models require enable, chargesoc, start, end and cycles.
- `charging_plan_defaulted_fields` on the charge-limit number and schedule
  switch lists the fields filled with a fallback during the last write.
- After a successful schedule write, an optimistic override keeps the switch
  and start-time entity from falling back to `unknown` while the cloud catches
  up. Its source is `remote_control_confirmed`.

## Charge-limit verification

After a charge-limit write the coordinator compares the next readback with the
requested value and exposes:

- `charge_limit_write_requested`
- `charge_limit_write_readback`
- `charge_limit_write_confirmed` (`true`, `false` or `unverified`)

A mismatch is logged as a warning. It is not retried automatically, because a
T03 readback can be stale or a default even after a successful command.

## Contract tests

`tests/fixtures/leapmotor_api/contract.json` pins the payload shapes from
`markoceri/leapmotor-api` 0.6.0. `tests/test_contract_leapmotor_api.py` asserts
that the local cmdId 190 payloads match those fixtures. The upstream package is
**not** a runtime or test dependency; the fixture is checked in and the tests
run offline.

## Charging power limit

There is no verified cloud command for an adjustable AC charging-power limit.
`healthy_charging` (cmdId 480) is a battery-health mode, not a 2 kW / 3 kW
power limit. Use the wallbox/EVSE for real power control until an official app
capture confirms a vehicle-side payload.
