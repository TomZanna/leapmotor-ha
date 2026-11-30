"""Pure helpers for Leapmotor charging plans and schedules."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, time, timedelta
from typing import Any

CHARGE_MODE_ONCE = "once"
CHARGE_MODE_REPEAT = "repeat"
CHARGE_MODES = (CHARGE_MODE_ONCE, CHARGE_MODE_REPEAT)

DAY_NAMES = (1, 2, 3, 4, 5, 6, 7)
DAY_PRESETS: dict[str, tuple[int, ...]] = {
    "once": (),
    "daily": DAY_NAMES,
    "weekdays": (1, 2, 3, 4, 5),
    "weekends": (6, 7),
}

# The cloud stores the cycle mask as Monday..Sunday flags, for example
# "1,1,1,1,1,0,0" for weekdays. Older captures also used day-number lists,
# so parsing accepts both forms while new writes always use the flag mask.
CHARGE_PLAN_FIELDS_FULL = (
    "isEnable",
    "percent",
    "beginTime",
    "endTime",
    "cycles",
    "circulation",
    "recharge",
)
# Only these fields are required to consider a plan readable. Circulation and
# recharge are optional metadata that the cloud can omit for a valid plan.
CHARGE_PLAN_REQUIRED_FIELDS_FULL = (
    "isEnable",
    "percent",
    "beginTime",
    "endTime",
    "cycles",
)
# T03 exposes only an enable flag, a departure/start time and the cloud's
# chargesoc value. The official app has no end time, recurrence or weekday
# picker for this model; cmdId 190 nevertheless expects the full field set.
CHARGE_PLAN_FIELDS_T03 = ("isEnable", "percent", "beginTime")

# Per-field fallbacks ported from markoceri/leapmotor-api 0.6.0 (issue #18).
# The cloud omits fields that are not set, so a write must never be rejected
# just because an unchanged field is absent. Only fields the user explicitly
# changes are authoritative; everything else keeps its value or gets the
# documented default.
CHARGE_PLAN_FIELD_DEFAULTS: dict[str, Any] = {
    "isEnable": 0,
    "percent": 100,
    "beginTime": "00:00",
    "endTime": "08:00",
    "cycles": "1,2,3,4,5,6,7",
    "circulation": 0,
    "recharge": 0,
}


def _safe_int(raw: Any) -> int | None:
    """Return an int for backend values, or None."""
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def normalize_charging_plan(plan: Any) -> dict[str, Any]:
    """Normalize status and appointment charge-plan key variants."""
    if not isinstance(plan, dict):
        return {}
    return {
        "isEnable": plan.get("isEnable", plan.get("chargeEnable")),
        "percent": plan.get("percent", plan.get("chargesoc")),
        "circulation": plan.get("circulation"),
        "cycles": plan.get("cycles"),
        "endTime": plan.get("endTime", plan.get("endtime")),
        "recharge": plan.get("recharge"),
        "beginTime": plan.get("beginTime", plan.get("starttime")),
        "updateTime": plan.get("updateTime", plan.get("update_time")),
    }


def merge_charging_plans(
    primary: dict[str, Any],
    fallback: dict[str, Any],
) -> dict[str, Any]:
    """Fill missing primary charge-plan values from a fallback source."""
    keys = set(primary) | set(fallback)
    return {
        key: primary.get(key) if primary.get(key) not in (None, "") else fallback.get(key)
        for key in keys
    }


def charging_plan_fields(car_type: object = None) -> tuple[str, ...]:
    """Return the charging-plan fields a model exposes.

    T03 only reports an enable flag, a start time and a chargesoc value. Every
    other EU model reports the full plan. Completeness checks use this list so
    T03 is not treated as permanently incomplete because ``endTime`` and
    ``cycles`` are absent by design.
    """
    if str(car_type or "").strip().upper() == "T03":
        return CHARGE_PLAN_FIELDS_T03
    return CHARGE_PLAN_REQUIRED_FIELDS_FULL


def charging_plan_is_complete(
    plan: dict[str, Any],
    car_type: object = None,
) -> bool:
    """Return whether a plan contains every field exposed by its model."""
    return not charging_plan_missing_fields(plan, car_type)


def charging_plan_missing_fields(
    plan: dict[str, Any],
    car_type: object = None,
) -> list[str]:
    """Return the model-specific plan fields that are absent or invalid."""
    missing: list[str] = []
    for field in charging_plan_fields(car_type):
        if field == "isEnable":
            if _safe_int(plan.get(field)) in (0, 1):
                continue
        elif field == "percent":
            if _safe_int(plan.get(field)) is not None:
                continue
        elif field in ("circulation", "recharge"):
            if _safe_int(plan.get(field)) is not None:
                continue
        elif plan.get(field) not in (None, ""):
            continue
        missing.append(field)
    return missing


def charging_plan_mode(plan: dict[str, Any]) -> str | None:
    """Return the documented one-off / recurring mode for a plan."""
    circulation = _safe_int(
        plan.get("circulation", plan.get("charging_planned_circulation"))
    )
    if circulation == 0:
        return CHARGE_MODE_ONCE
    if circulation == 1:
        return CHARGE_MODE_REPEAT
    return None


def charging_plan_days(plan: dict[str, Any]) -> tuple[int, ...] | None:
    """Return the active weekdays as Monday=1..Sunday=7 when parseable."""
    cycles = plan.get("cycles", plan.get("charging_planned_cycles"))
    if not isinstance(cycles, str) or not cycles.strip():
        return None
    parts = [part.strip() for part in cycles.split(",") if part.strip()]
    if not parts:
        return None
    try:
        values = [int(part) for part in parts]
    except (TypeError, ValueError):
        return None

    if len(values) == 7 and all(value in (0, 1) for value in values):
        return tuple(index + 1 for index, value in enumerate(values) if value == 1)
    if all(1 <= value <= 7 for value in values):
        return tuple(dict.fromkeys(values))
    return None


def days_preset(plan: dict[str, Any]) -> str | None:
    """Return the matching day preset for a plan, or None for custom days."""
    days = charging_plan_days(plan)
    if days is None:
        return None
    selected = set(days)
    for name, preset in DAY_PRESETS.items():
        if selected == set(preset):
            return name
    return None


def cycles_from_days(days: Iterable[int]) -> str:
    """Convert Monday=1..Sunday=7 days to the cloud cycle flag mask."""
    selected: set[int] = set()
    for raw_day in days:
        try:
            day = int(raw_day)
        except (TypeError, ValueError) as exc:
            raise ValueError("days must contain integers from 1 to 7") from exc
        if not 1 <= day <= 7:
            raise ValueError("days must contain integers from 1 to 7")
        selected.add(day)
    return ",".join("1" if day in selected else "0" for day in DAY_NAMES)


def _schedule_time_parts(raw: Any) -> tuple[int, int, int, bool] | None:
    """Return parsed hour/minute/second and whether seconds were supplied."""
    if not isinstance(raw, str):
        return None
    parts = raw.strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        second = int(parts[2]) if len(parts) == 3 else 0
    except (TypeError, ValueError):
        return None
    if not 0 <= hour <= 23 or not 0 <= minute <= 59 or not 0 <= second <= 59:
        return None
    return hour, minute, second, len(parts) == 3


def schedule_time_value(raw: Any) -> time | None:
    """Return a Home Assistant time value for a schedule field."""
    parsed = _schedule_time_parts(raw)
    if parsed is None:
        return None
    return time(*parsed[:3])


def validate_schedule_time(raw: Any) -> str:
    """Validate and normalize an HH:MM or HH:MM:SS schedule value."""
    parsed = _schedule_time_parts(raw)
    if parsed is None:
        raise ValueError("Schedule time must use HH:MM or HH:MM:SS")
    hour, minute, second, with_seconds = parsed
    if with_seconds:
        return f"{hour:02d}:{minute:02d}:{second:02d}"
    return f"{hour:02d}:{minute:02d}"


def format_schedule_time(value: time, existing: Any = None) -> str:
    """Format a time value using the seconds shape already used by the plan."""
    parsed = _schedule_time_parts(existing)
    if parsed is not None and parsed[3]:
        return f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}"
    return f"{value.hour:02d}:{value.minute:02d}"


def neutral_schedule_time(now: datetime, existing: Any = None) -> str:
    """Return the app-style neutral start for a disabled charging schedule.

    The official app disables a schedule by moving the start time to the current
    local time or one minute before it, so the vehicle computes zero minutes of
    waiting instead of pausing an active charge for a future window. Midnight
    is handled by using 00:00 rather than 23:59, which would look like a future
    start on the current day.
    """
    candidate = (now - timedelta(minutes=1)).replace(second=0, microsecond=0)
    if candidate.date() != now.date():
        candidate = now.replace(minute=0, second=0, microsecond=0)
    return format_schedule_time(candidate.time(), existing)


def apply_charging_plan_changes(
    plan: dict[str, Any],
    *,
    enabled: bool | None = None,
    soc_limit: int | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    mode: str | None = None,
    days: Iterable[int] | None = None,
    cycles: str | None = None,
    recharge: int | None = None,
) -> dict[str, Any]:
    """Return a plan with explicit changes applied, preserving everything else."""
    result = dict(plan)
    if enabled is not None:
        result["isEnable"] = 1 if enabled else 0
    if soc_limit is not None:
        limit = int(soc_limit)
        if not 1 <= limit <= 100:
            raise ValueError("Charge limit must be between 1 and 100")
        result["percent"] = limit
    if start_time is not None:
        result["beginTime"] = validate_schedule_time(start_time)
    if end_time is not None:
        result["endTime"] = validate_schedule_time(end_time)
    if mode is not None:
        if mode not in CHARGE_MODES:
            raise ValueError(f"Unsupported charging schedule mode: {mode}")
        result["circulation"] = 0 if mode == CHARGE_MODE_ONCE else 1
    if days is not None and cycles is not None:
        raise ValueError("Specify either days or cycles, not both")
    if days is not None:
        day_values = list(days)
        result["cycles"] = cycles_from_days(day_values)
        if mode is None:
            # No weekdays means a one-off schedule; selected weekdays mean a
            # recurring schedule. An explicit mode always wins.
            result["circulation"] = 1 if day_values else 0
    if cycles is not None:
        result["cycles"] = str(cycles)
    if recharge is not None:
        result["recharge"] = 0 if int(recharge) == 0 else 1
    return result


def build_charging_plan_write(
    plan: dict[str, Any],
    car_type: object = None,
) -> tuple[dict[str, Any], list[str]]:
    """Build the cmdId 190 payload, filling genuinely missing fields.

    The read-modify-write must preserve every field the cloud returned and must
    not reject a plan just because an unchanged field is absent. This mirrors
    markoceri/leapmotor-api 0.6.0 (issue #18) and the pre-0.7.3 behaviour that
    owners reported working on the T03.

    Returns the payload and the list of fields filled with a fallback so the
    caller can expose ``charging_plan_defaulted_fields`` in diagnostics.
    """
    resolved = dict(plan)
    defaulted: list[str] = []

    for field in CHARGE_PLAN_FIELDS_FULL:
        value = resolved.get(field)
        if field == "percent":
            limit = _safe_int(value)
            if limit is None or not 1 <= limit <= 100:
                resolved[field] = CHARGE_PLAN_FIELD_DEFAULTS[field]
                defaulted.append(field)
        elif field in ("isEnable", "circulation", "recharge"):
            if _safe_int(value) is None:
                resolved[field] = CHARGE_PLAN_FIELD_DEFAULTS[field]
                defaulted.append(field)
        elif value is None or value == "":
            resolved[field] = CHARGE_PLAN_FIELD_DEFAULTS[field]
            defaulted.append(field)

    payload = {
        "chargeEnable": 1 if _safe_int(resolved.get("isEnable")) else 0,
        "chargesoc": int(_safe_int(resolved.get("percent")) or 0),
        "circulation": _safe_int(resolved.get("circulation")) or 0,
        "cycles": str(resolved.get("cycles")),
        "endtime": str(resolved.get("endTime")),
        "recharge": _safe_int(resolved.get("recharge")) or 0,
        "starttime": str(resolved.get("beginTime")),
    }
    return payload, defaulted


def build_charging_plan_payload(
    plan: dict[str, Any],
    car_type: object = None,
) -> dict[str, Any]:
    """Return the cmdId 190 payload for a plan.

    Missing unchanged fields are filled with documented defaults instead of
    blocking the write. Input that the user explicitly changes is still
    validated by :func:`apply_charging_plan_changes`.
    """
    payload, _ = build_charging_plan_write(plan, car_type)
    return payload
