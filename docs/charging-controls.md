# Charging controls

The integration exposes the charging plan through native Home Assistant
entities. Every control is created for every EU vehicle, including T03. The
vehicle PIN is required for writes; unsupported commands are reported as
Home Assistant errors instead of being hidden or silently ignored.

## Entities

| Entity | Purpose |
|---|---|
| `number.<vehicle>_charge_limit` | Target state of charge |
| `switch.<vehicle>_charging` | Start or stop the current charging session |
| `switch.<vehicle>_charging_schedule` | Enable or disable the vehicle schedule |
| `switch.<vehicle>_healthy_charging` | Vehicle healthy-charging mode |
| `time.<vehicle>_charging_schedule_start_time` | Schedule start time |
| `time.<vehicle>_charging_schedule_end_time` | Schedule end time |
| `select.<vehicle>_charging_schedule_mode` | `once` or `repeat` |
| `select.<vehicle>_charging_schedule_days` | `daily`, `weekdays`, `weekends` |
| `binary_sensor.<vehicle>_charging_plan_complete` | Whether all fields required for a safe write are present |
| `sensor.<vehicle>_charging_planned_cycles` | Raw cycle mask for diagnostics |

Raw schedule diagnostics are also exposed as attributes on the schedule switch
and the charge-limit number.

## Services

### Set a charge limit

```yaml
action: leapmotor.set_charge_limit
data:
  entity_id: number.c10_charge_limit
  charge_limit_percent: 85
```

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

- The integration reads the current plan from `config.3` and, when necessary,
  from the `getAppointment` endpoint (cmdId 190).
- Fields that are not supplied by the user are preserved.
- A write is rejected when the resulting plan is incomplete; the missing field
  names are included in the error.
- `leapmotor.start_charging` and `leapmotor.stop_charging` use cmdId 193.
- `leapmotor.set_healthy_charging` uses cmdId 480.
- `leapmotor.set_charging_schedule` uses cmdId 190.

## T03 and unverified commands

T03 currently accepts the same controls so that the owner can test which
commands are blocked by the vehicle and which depend on on-board settings.
A cloud-accepted command does not prove that the car applied it. Use the
entity state and diagnostics after each test.

## Charging power limit

There is no verified cloud command for an adjustable AC charging-power limit.
`healthy_charging` (cmdId 480) is a battery-health mode, not a 2 kW / 3 kW
power limit. Use the wallbox/EVSE for real power control until an official app
capture confirms a vehicle-side payload.

## Schedule mode and cycle mask

`circulation=0` is treated as a one-off schedule and `circulation=1` as a
recurring schedule. New writes use a Monday..Sunday cycle flag mask, for
example `1,1,1,1,1,0,0` for weekdays. Existing raw values are preserved when
the format is not recognised. The raw values remain available in diagnostics.
