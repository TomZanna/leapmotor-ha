# Climate schedule and air position

The integration exposes the vehicle climate pre-conditioning schedule through
native entities and services. The T03 app can only schedule climate, so this
path is the main programmable feature for that model.

## Air position codes

The vehicle reports the outlet position in `acWindDirection` as a raw code:

| Code | Position | Home Assistant swing mode |
|---|---|---|
| 0 | Face vents | `face` |
| 1 | Face + feet | `face_feet` |
| 2 | Feet | `feet` |
| 3 | Windshield + feet | `windshield_feet` |
| 4 | Windshield | `windshield` |

The same mapping is used when a code is written back in the `wshld` field of
cmdId 170 (climate), 171 (climate schedule) and 360/361 (prepare car).
`air_position` accepts the name or the raw code:

```yaml
action: leapmotor.set_climate
data:
  entity_id: climate.c10_climate
  mode: cold
  air_position: feet
```

The legacy `air_direction` field remains as an alias and accepts the same five
names. `windshield_defrost: true` maps to code 4.

The climate entity exposes the current raw code in `raw_air_position_code` and
the mapped name in `climate_air_direction_name`. Unknown values stay unknown
instead of being guessed.

## Entities

Created only when the vehicle returns a readable schedule list:

| Entity | Purpose |
|---|---|
| `switch.<vehicle>_climate_schedule` | Enable or disable the primary entry |
| `time.<vehicle>_climate_schedule_start_time` | Start time of the primary entry |
| `select.<vehicle>_climate_schedule_days` | `daily`, `weekdays`, `weekends` |

`select` shows no option for custom day sets; the raw days stay available in
the attributes. The start-time entity keeps the existing date and only changes
the time of day.

The entities support both commands used by the cloud:

- cmdId 171 (`appointment_171`) for the climate AC schedule;
- cmdId 361 (`appointment_361`) for the one-touch prepare-car schedule.

At every poll on the T03 the integration probes both endpoints. The first
readable one with entries is used and reported as `climate_schedule_source`.
If neither is readable, no climate schedule entities are created. The climate
schedule services also fall back to cmdId 361 when cmdId 171 is explicitly
rejected but a prepare-car schedule is readable.

## Services

### Update or append one entry

```yaml
action: leapmotor.set_climate_schedule
data:
  entity_id: switch.leapmotor_t03_climate_schedule
  start_time: "2026-12-01 07:30:00"
  temperature: 22
  fan_speed: 4
  days: [3, 4]
  enabled: true
  air_position: windshield_feet
```

The cloud treats `controls` as a full-state list. The integration reads the
current list and:

- replaces the entry with the same `set_id`;
- otherwise appends a new entry;
- only replaces the whole list when `replace_all: true`.

`days` uses the app mapping `0=Sunday` through `6=Saturday`. An empty list is a
one-time schedule. This is intentionally different from the charging plan,
which uses Monday=1 through Sunday=7.

### Remove one entry

```yaml
action: leapmotor.remove_climate_schedule
data:
  entity_id: switch.leapmotor_t03_climate_schedule
  set_id: "ios_... "
```

### Cancel all entries

```yaml
action: leapmotor.cancel_climate_schedule
data:
  entity_id: switch.leapmotor_t03_climate_schedule
```

## Prepare-car schedule

`leapmotor.set_prepare_car_schedule` uses the same upsert behaviour and accepts
`replace_all` and `air_position`. It wraps the one-touch bundle (climate, seats,
steering-wheel heat, mirror heat, navigation) in cmdId 361.

## Limitations

- The exact command used by every T03 firmware is not documented. The probe
  chooses 171 when it is readable, otherwise 361. The result is recorded in
  diagnostics as `climate_schedule_source`.
- The cloud can return an empty but readable list (source reported) or an
  explicit permission error (source `unavailable`).
- Air-position writes are based on the confirmed 0–4 readback mapping. If a
  firmware expects a different `position`/`wshld` combination, only
  `_air_position_fields` needs to be adjusted.
