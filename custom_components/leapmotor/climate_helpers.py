"""Pure state and payload helpers for the Leapmotor climate entity."""

from __future__ import annotations

from datetime import date, time as dt_time
from typing import Any

# These values intentionally match Home Assistant's HVACMode strings.
HVAC_OFF = "off"
HVAC_COOL = "cool"
HVAC_HEAT = "heat"
HVAC_FAN_ONLY = "fan_only"
HVAC_MODES = (HVAC_OFF, HVAC_COOL, HVAC_HEAT, HVAC_FAN_ONLY)

FAN_MODES = ("1", "2", "3", "4", "5", "6", "7")

SWING_FACE = "face"
SWING_WINDSHIELD = "windshield"

PRESET_FRESH_AIR = "fresh_air"
PRESET_RECIRCULATION = "recirculation"
PRESET_MODES = (PRESET_FRESH_AIR, PRESET_RECIRCULATION)

MIN_TEMP = 18
MAX_TEMP = 32
DEFAULT_TEMP = 24
DEFAULT_FAN = "3"

# Raw air-outlet positions confirmed by the vehicle's acWindDirection field.
# 0 face, 1 face+feet, 2 feet, 3 windshield+feet, 4 windshield.
AIR_POSITION_CODES: dict[str, int] = {
    "face": 0,
    "face_feet": 1,
    "feet": 2,
    "windshield_feet": 3,
    "windshield": 4,
}
AIR_POSITION_NAMES: dict[int, str] = {
    code: name for name, code in AIR_POSITION_CODES.items()
}
SWING_MODES = tuple(AIR_POSITION_CODES)

# Climate schedules use the app mapping 0=Sunday .. 6=Saturday. This is
# intentionally different from the charging plan, which uses Monday=1..Sunday=7.
CLIMATE_SCHEDULE_DAY_PRESETS: dict[str, tuple[int, ...]] = {
    "once": (),
    "daily": (0, 1, 2, 3, 4, 5, 6),
    "weekdays": (1, 2, 3, 4, 5),
    "weekends": (0, 6),
}


_HVAC_TO_CLIMATE_MODE = {
    HVAC_COOL: "cold",
    HVAC_HEAT: "hot",
    HVAC_FAN_ONLY: "nohotcold",
}
_CLIMATE_MODE_TO_HVAC = {
    "fast_cool": HVAC_COOL,
    "fast_heat": HVAC_HEAT,
    "quick_ventilation": HVAC_FAN_ONLY,
}
# APK-derived acCoolingAndHeating values (0=wind, 1=cold, 2=hot).
_COOLING_HEATING_TO_HVAC = {
    0: HVAC_FAN_ONLY,
    1: HVAC_COOL,
    2: HVAC_HEAT,
}


def _safe_int(raw: Any) -> int | None:
    """Return an int for backend values, or None."""
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _safe_float(raw: Any) -> float | None:
    """Return a float for backend values, or None."""
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def hvac_mode_from_status(
    *,
    climate_on: Any,
    cooling_heating_mode: Any,
    climate_mode: Any,
) -> str | None:
    """Map Leapmotor climate signals to a Home Assistant HVAC mode string."""
    if climate_on is False:
        return HVAC_OFF
    if climate_on is None:
        return None

    normalized_mode = str(climate_mode or "").strip().lower()
    if normalized_mode in _CLIMATE_MODE_TO_HVAC:
        return _CLIMATE_MODE_TO_HVAC[normalized_mode]

    return _COOLING_HEATING_TO_HVAC.get(_safe_int(cooling_heating_mode))


def target_temperature_from_status(status: dict[str, Any]) -> float | None:
    """Return the single-zone target temperature from normalized status data."""
    for key in ("climate_set_temp_left_c", "climate_set_temp_right_c"):
        value = _safe_float(status.get(key))
        if value is not None and MIN_TEMP <= value <= MAX_TEMP:
            return value
    return None


def fan_mode_from_values(*values: Any) -> str | None:
    """Return the first plausible fan level as a Home Assistant fan-mode string."""
    for value in values:
        level = _safe_int(value)
        if level is not None and 1 <= level <= 7:
            return str(level)
    return None


def swing_mode_from_windshield(windshield_defrosting: Any) -> str | None:
    """Map the windshield defrost signal to the exclusive outlet position."""
    if windshield_defrosting is None:
        return None
    return SWING_WINDSHIELD if bool(windshield_defrosting) else SWING_FACE


def air_position_code(value: Any) -> int | None:
    """Return the raw 0..4 air-outlet code for a name, code or numeric string."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 4 else None
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text.isdigit():
        code = int(text)
        return code if 0 <= code <= 4 else None
    return AIR_POSITION_CODES.get(text)


def air_position_name(value: Any) -> str | None:
    """Return the stable air-outlet name for a raw code or name."""
    code = air_position_code(value)
    return AIR_POSITION_NAMES.get(code) if code is not None else None


def swing_mode_from_air_direction(raw: Any) -> str | None:
    """Map the acWindDirection raw code to a Home Assistant swing mode."""
    return air_position_name(raw)


def climate_schedule_time(raw: Any) -> dt_time | None:
    """Return the time-of-day part of a climate schedule start string."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    candidate = text[-8:] if " " in text else text
    parts = candidate.split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
        second = int(parts[2]) if len(parts) == 3 else 0
    except (TypeError, ValueError):
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return dt_time(hour, minute, second)


def format_climate_schedule_start(value: dt_time, existing: Any = None) -> str:
    """Return the app's ``yyyy-MM-dd HH:mm:00`` format, keeping the date."""
    day = date.today().isoformat()
    raw = str(existing or "").strip()
    if len(raw) >= 10:
        try:
            day = date.fromisoformat(raw[:10]).isoformat()
        except ValueError:
            pass
    return f"{day} {value.hour:02d}:{value.minute:02d}:00"


def normalize_climate_schedule_days(days: Any) -> list[int]:
    """Normalize app weekday values where 0=Sunday and 6=Saturday."""
    values = days if isinstance(days, (list, tuple, set)) else []
    normalized: list[int] = []
    for day in values:
        try:
            day_int = int(day)
        except (TypeError, ValueError):
            continue
        if 0 <= day_int <= 6 and day_int not in normalized:
            normalized.append(day_int)
    return normalized


def climate_schedule_day_preset(days: Any) -> str | None:
    """Return the matching weekday preset, or None for custom days."""
    normalized = normalize_climate_schedule_days(days)
    if not normalized:
        return "once"
    selected = set(normalized)
    for name, preset in CLIMATE_SCHEDULE_DAY_PRESETS.items():
        if name != "once" and selected == set(preset):
            return name
    return None


def _climate_air_condition(entry: Any) -> dict[str, Any]:
    """Return the nested prepare-car air-condition block, if present."""
    current = entry if isinstance(entry, dict) else {}
    air_condition = current.get("datacontent", {})
    if not isinstance(air_condition, dict):
        air_condition = {}
    air_condition = air_condition.get("air_condition", {})
    return air_condition if isinstance(air_condition, dict) else {}


def climate_schedule_field(entry: Any, key: str, default: Any = None) -> Any:
    """Read a top-level or nested schedule field without inventing values."""
    current = entry if isinstance(entry, dict) else {}
    value = current.get(key)
    if value in (None, ""):
        value = _climate_air_condition(entry).get(key)
    return default if value in (None, "") else value


def climate_schedule_state(entries: Any) -> dict[str, Any]:
    """Return the primary climate-schedule state for entities and diagnostics."""
    entry = entries[0] if isinstance(entries, list) and entries else {}
    if not isinstance(entry, dict):
        entry = {}
    raw_enabled = entry.get("on", entry.get("enable"))
    if raw_enabled is None:
        enabled = None
    else:
        enabled = str(raw_enabled).strip().lower() in ("1", "true", "on")
    days = normalize_climate_schedule_days(entry.get("days"))
    code = air_position_code(climate_schedule_field(entry, "wshld"))
    return {
        "available": bool(entry),
        "set_id": entry.get("set_id"),
        "enabled": enabled,
        "start": entry.get("start_time"),
        "days": days,
        "day_preset": climate_schedule_day_preset(days),
        "temperature": int(climate_schedule_field(entry, "temperature", 26)),
        "fan_speed": int(climate_schedule_field(entry, "windlevel", 4)),
        "mode": climate_schedule_field(entry, "mode", "nohotcold"),
        "air_position": AIR_POSITION_NAMES.get(code) if code is not None else None,
        "air_position_code": code,
        "entry": entry,
    }


def climate_schedule_write_kwargs(
    entry: Any,
    *,
    start_time: str,
    enabled: bool | None = None,
    days: Any = None,
    temperature: int | None = None,
    fan_speed: int | None = None,
    mode: str | None = None,
    operate: str | None = None,
    recirculate: bool | None = None,
    air_position: str | int | None = None,
) -> dict[str, Any]:
    """Build climate/prepare-car schedule kwargs from an existing entry."""
    current = entry if isinstance(entry, dict) else {}
    raw_enabled = current.get("on", current.get("enable"))
    if enabled is None:
        enabled = str(raw_enabled).strip().lower() in ("1", "true", "on")
    resolved_temperature = (
        temperature
        if temperature is not None
        else int(climate_schedule_field(current, "temperature", 26))
    )
    resolved_fan = (
        fan_speed
        if fan_speed is not None
        else int(climate_schedule_field(current, "windlevel", 4))
    )
    resolved_mode = (
        mode
        if mode is not None
        else str(climate_schedule_field(current, "mode", "nohotcold"))
    )
    resolved_operate = (
        operate
        if operate is not None
        else str(climate_schedule_field(current, "operate", "manual"))
    )
    resolved_recirculate = (
        recirculate
        if recirculate is not None
        else str(climate_schedule_field(current, "circle", "out")).strip().lower()
        == "in"
    )
    resolved_days = normalize_climate_schedule_days(
        days if days is not None else climate_schedule_field(current, "days", [])
    )
    resolved_air_position = (
        air_position
        if air_position is not None
        else air_position_code(climate_schedule_field(current, "wshld"))
    )
    return {
        "start_time": start_time,
        "mode": resolved_mode,
        "operate": resolved_operate,
        "temperature": resolved_temperature,
        "fan_speed": resolved_fan,
        "recirculate": resolved_recirculate,
        "air_position": resolved_air_position,
        "days": resolved_days,
        "enabled": bool(enabled),
        "set_id": current.get("set_id"),
    }


def preset_mode_from_recirculation(air_recirculation: Any) -> str | None:
    """Map the recirculation signal to the climate air-source preset."""
    if air_recirculation is None:
        return None
    return PRESET_RECIRCULATION if bool(air_recirculation) else PRESET_FRESH_AIR


def fallback_hvac_mode(
    current_hvac_mode: str | None,
    target_temperature: float | None,
) -> str:
    """Choose an operating mode when a setter is used while climate is off."""
    if current_hvac_mode in (HVAC_COOL, HVAC_HEAT, HVAC_FAN_ONLY):
        return current_hvac_mode
    if target_temperature is not None and target_temperature >= 26:
        return HVAC_HEAT
    return HVAC_COOL


def build_climate_request(
    *,
    hvac_mode: str | None,
    temperature: float | None,
    fan_mode: str | None,
    swing_mode: str | None,
    preset_mode: str | None,
    target_temperature: float | None = None,
    air_position: str | int | None = None,
) -> dict[str, Any]:
    """Build kwargs for LeapmotorApiClient.set_climate."""
    resolved_hvac_mode = fallback_hvac_mode(hvac_mode, target_temperature)
    if resolved_hvac_mode not in _HVAC_TO_CLIMATE_MODE:
        raise ValueError(f"Unsupported climate HVAC mode: {resolved_hvac_mode}")

    resolved_temperature = _safe_float(temperature)
    if resolved_temperature is None:
        resolved_temperature = _safe_float(target_temperature)
    if resolved_temperature is None:
        resolved_temperature = DEFAULT_TEMP
    resolved_temperature = int(round(resolved_temperature))
    resolved_temperature = min(max(resolved_temperature, MIN_TEMP), MAX_TEMP)

    resolved_fan = _safe_int(fan_mode)
    if resolved_fan is None or not 1 <= resolved_fan <= 7:
        resolved_fan = int(DEFAULT_FAN)

    resolved_position = (
        air_position_name(air_position)
        or air_position_name(swing_mode)
        or SWING_FACE
    )
    resolved_code = air_position_code(resolved_position) or 0
    resolved_preset = (
        preset_mode if preset_mode in PRESET_MODES else PRESET_FRESH_AIR
    )
    windshield_defrost = resolved_code == AIR_POSITION_CODES[SWING_WINDSHIELD]

    return {
        "mode": _HVAC_TO_CLIMATE_MODE[resolved_hvac_mode],
        "temperature": resolved_temperature,
        "fan_speed": resolved_fan,
        "recirculate": resolved_preset == PRESET_RECIRCULATION,
        "windshield_defrost": windshield_defrost,
        "air_direction": resolved_position,
        "air_position": resolved_position,
        "air_position_code": resolved_code,
    }
