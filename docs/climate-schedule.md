# Climate schedule and air position

The integration exposes the vehicle climate pre-conditioning schedule through
native entities and services. The T03 app can only schedule climate, so this
path is the main programmable feature for that model.

## Air position codes (read-only)

The vehicle reports the outlet position in `acWindDirection` as a raw code:

| Code | Position | Home Assistant name |
|---|---|---|
| 0 | Face vents | `face` |
| 1 | Face + feet | `face_feet` |
| 2 | Feet | `feet` |
| 3 | Windshield + feet | `windshield_feet` |
| 4 | Windshield | `windshield` |

The position is **read-only**: remote commands cannot change the swing mode.
The integration only maps the reported code to a readable name. The climate
entity exposes:

- `raw_air_position_code` (0–4);
- `climate_air_direction_name` (mapped name).

The diagnostic sensor `sensor.<vehicle>_climate_air_direction` keeps the raw
value and adds the same mapped name/options. Unknown values stay unknown
instead of being guessed. `air_position` / `air_direction` are not accepted by
the climate services.

## Entities

Created only when the vehicle returns a readable schedule list:

| Entity | Purpose |
|---|---|
| `switch.<vehicle>_climate_schedule` | Enable or disable the primary entry |
| `time.<vehicle>_climate_schedule_start_time` | Start time of the primary entry |
| `select.<vehicle>_climate_schedule_days` | `once`, `daily`, `weekdays`, `weekends` |
| `number.<vehicle>_climate_schedule_temperature` | Scheduled target temperature |
| `select.<vehicle>_climate_schedule_fan` | Scheduled fan level `1`–`7` |
| `select.<vehicle>_climate_schedule_mode` | Scheduled `cold` / `hot` / `nohotcold` |

The scheduled climate is configured independently from the immediate climate
entity. Changing temperature, fan or mode through these entities writes only
the schedule entry and never sends the immediate cmdId 170 command. Conversely,
the climate entity never changes the schedule entry.

`select` shows no option for custom day sets; the raw days stay available in
the attributes. The start-time entity keeps the existing date and only changes
the time of day. The temperature/fan/mode entities preserve the start time,
days, enabled flag and `set_id`.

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
```

Omitted fields (mode, operate, temperature, fan speed, recirculate, days,
enabled) preserve the current entry. `days: []` (or selecting `once`) creates a
one-time schedule.

The cloud treats `controls` as a full-state list. The integration reads the
current list and:

- replaces the entry with the same `set_id`;
- otherwise appends a new entry;
- only replaces the whole list when `replace_all: true`.

`days` uses the app mapping `0=Sunday` through `6=Saturday`. An empty list is a
one-time schedule; `once` in the select writes an empty list. This is
intentionally different from the charging plan, which uses Monday=1 through
Sunday=7.

## Immediate versus scheduled climate

| Scope | Command | Entities |
|---|---|---|
| Immediate | cmdId 170 | `climate.<vehicle>_climate` |
| Scheduled | cmdId 171/361 | switch, time, days, temperature, fan, mode |

The immediate entity reads live climate state and sends immediate commands.
The schedule entities read/write only the primary scheduled entry. The swing
mode is read-only in both scopes.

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
`replace_all`. It wraps the one-touch bundle (climate, seats, steering-wheel
heat, mirror heat, navigation) in cmdId 361.

## Limitations

- The exact command used by every T03 firmware is not documented. The probe
  chooses 171 when it is readable, otherwise 361. The result is recorded in
  diagnostics as `climate_schedule_source`.
- The cloud can return an empty but readable list (source reported) or an
  explicit permission error (source `unavailable`).
- Swing mode is read-only; the integration never sends a user-selected
  position. Existing entry positions are preserved and new entries use the last
  reported `acWindDirection` (or 0 when unknown).
