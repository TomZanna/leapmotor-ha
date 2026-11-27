"""Pure state and payload helpers for the Leapmotor climate entity."""

from __future__ import annotations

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
SWING_MODES = (SWING_FACE, SWING_WINDSHIELD)

PRESET_FRESH_AIR = "fresh_air"
PRESET_RECIRCULATION = "recirculation"
PRESET_MODES = (PRESET_FRESH_AIR, PRESET_RECIRCULATION)

MIN_TEMP = 18
MAX_TEMP = 32
DEFAULT_TEMP = 24
DEFAULT_FAN = "3"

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

    resolved_swing = swing_mode if swing_mode in SWING_MODES else SWING_FACE
    resolved_preset = (
        preset_mode if preset_mode in PRESET_MODES else PRESET_FRESH_AIR
    )
    windshield_defrost = resolved_swing == SWING_WINDSHIELD

    return {
        "mode": _HVAC_TO_CLIMATE_MODE[resolved_hvac_mode],
        "temperature": resolved_temperature,
        "fan_speed": resolved_fan,
        "recirculate": resolved_preset == PRESET_RECIRCULATION,
        "windshield_defrost": windshield_defrost,
        "air_direction": resolved_swing,
    }
