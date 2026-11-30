"""Tests for the pure charging-plan helpers."""

from __future__ import annotations

from datetime import datetime, time
import importlib.util
from pathlib import Path
import sys
import unittest

MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "leapmotor"
    / "charging_helpers.py"
)
SPEC = importlib.util.spec_from_file_location("leapmotor_charging_helpers", MODULE_PATH)
assert SPEC and SPEC.loader
charging = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = charging
SPEC.loader.exec_module(charging)


class PlanNormalizationTests(unittest.TestCase):
    """Keep status and appointment charge-plan variants compatible."""

    def test_normalizes_status_and_appointment_keys(self) -> None:
        plan = charging.normalize_charging_plan(
            {
                "chargeEnable": "1",
                "chargesoc": "80",
                "starttime": "23:00",
                "endtime": "07:00",
                "cycles": "1,1,1,1,1,0,0",
                "circulation": 1,
                "recharge": 0,
            }
        )
        self.assertEqual(plan["isEnable"], "1")
        self.assertEqual(plan["percent"], "80")
        self.assertEqual(plan["beginTime"], "23:00")
        self.assertEqual(plan["endTime"], "07:00")
        self.assertEqual(plan["circulation"], 1)

    def test_merge_fills_only_missing_values(self) -> None:
        primary = charging.normalize_charging_plan({"percent": 90, "beginTime": ""})
        fallback = charging.normalize_charging_plan(
            {"percent": 80, "beginTime": "22:00", "endTime": "06:00"}
        )
        merged = charging.merge_charging_plans(primary, fallback)
        self.assertEqual(merged["percent"], 90)
        self.assertEqual(merged["beginTime"], "22:00")
        self.assertEqual(merged["endTime"], "06:00")

    def test_complete_and_missing_fields(self) -> None:
        complete = {
            "isEnable": 1,
            "percent": 80,
            "beginTime": "23:00",
            "endTime": "07:00",
            "cycles": "1,1,1,1,1,0,0",
            "circulation": 1,
            "recharge": 0,
        }
        self.assertTrue(charging.charging_plan_is_complete(complete))
        self.assertEqual(charging.charging_plan_missing_fields(complete), [])
        incomplete = {"percent": 80, "beginTime": "23:00"}
        self.assertFalse(charging.charging_plan_is_complete(incomplete))
        self.assertEqual(
            charging.charging_plan_missing_fields(incomplete),
            ["isEnable", "endTime", "cycles"],
        )

    def test_t03_completeness_only_requires_its_fields(self) -> None:
        plan = {"isEnable": 1, "percent": 100, "beginTime": "20:16"}
        self.assertTrue(charging.charging_plan_is_complete(plan, "T03"))
        self.assertEqual(charging.charging_plan_missing_fields(plan, "T03"), [])
        self.assertFalse(charging.charging_plan_is_complete(plan, "B10"))
        self.assertEqual(charging.charging_plan_fields(" t03 "), ("isEnable", "percent", "beginTime"))


class ModeAndDaysTests(unittest.TestCase):
    """Cover documented one-off/repeat and weekday conversions."""

    def test_mode_from_circulation(self) -> None:
        self.assertEqual(charging.charging_plan_mode({"circulation": 0}), "once")
        self.assertEqual(charging.charging_plan_mode({"circulation": "1"}), "repeat")
        self.assertIsNone(charging.charging_plan_mode({}))
        self.assertEqual(
            charging.charging_plan_mode({"charging_planned_circulation": 1}),
            "repeat",
        )
        self.assertEqual(
            charging.charging_plan_days({"charging_planned_cycles": "1,1,1,1,1,0,0"}),
            (1, 2, 3, 4, 5),
        )

    def test_flag_mask_and_day_list_are_both_accepted(self) -> None:
        flag_mask = {"cycles": "1,1,1,1,1,0,0"}
        day_list = {"cycles": "1,3,5"}
        self.assertEqual(charging.charging_plan_days(flag_mask), (1, 2, 3, 4, 5))
        self.assertEqual(charging.charging_plan_days(day_list), (1, 3, 5))
        self.assertEqual(charging.days_preset(flag_mask), "weekdays")
        self.assertIsNone(charging.days_preset(day_list))

    def test_cycles_from_days(self) -> None:
        self.assertEqual(
            charging.cycles_from_days([1, 2, 3, 4, 5]),
            "1,1,1,1,1,0,0",
        )
        self.assertEqual(
            charging.cycles_from_days([6, 7]),
            "0,0,0,0,0,1,1",
        )
        with self.assertRaises(ValueError):
            charging.cycles_from_days([0])
        with self.assertRaises(ValueError):
            charging.cycles_from_days([8])


class TimeTests(unittest.TestCase):
    """Validate schedule time parsing and formatting."""

    def test_parse_and_format(self) -> None:
        self.assertEqual(charging.schedule_time_value("23:05"), time(23, 5))
        self.assertEqual(charging.schedule_time_value("23:05:30"), time(23, 5, 30))
        self.assertIsNone(charging.schedule_time_value("25:00"))
        self.assertEqual(charging.validate_schedule_time("7:05"), "07:05")
        self.assertEqual(charging.format_schedule_time(time(7, 5), "23:00"), "07:05")
        self.assertEqual(
            charging.format_schedule_time(time(7, 5, 30), "23:00:00"),
            "07:05:30",
        )

    def test_neutral_schedule_time(self) -> None:
        self.assertEqual(
            charging.neutral_schedule_time(datetime(2026, 12, 1, 15, 30)),
            "15:29",
        )
        self.assertEqual(
            charging.neutral_schedule_time(
                datetime(2026, 12, 1, 15, 30), "20:16:00"
            ),
            "15:29:00",
        )
        self.assertEqual(
            charging.neutral_schedule_time(datetime(2026, 12, 1, 0, 0)),
            "00:00",
        )
        self.assertEqual(
            charging.neutral_schedule_time(datetime(2026, 12, 1, 0, 0, 30)),
            "00:00",
        )


class PlanChangeTests(unittest.TestCase):
    """Verify read-modify-write behavior and payload construction."""

    def base_plan(self) -> dict[str, object]:
        return {
            "isEnable": 1,
            "percent": 90,
            "beginTime": "23:00",
            "endTime": "07:00",
            "cycles": "1,1,1,1,1,0,0",
            "circulation": 1,
            "recharge": 0,
        }

    def test_changes_preserve_unspecified_fields(self) -> None:
        changed = charging.apply_charging_plan_changes(
            self.base_plan(),
            mode="once",
            start_time="22:30",
            days=[6, 7],
        )
        self.assertEqual(changed["circulation"], 0)
        self.assertEqual(changed["beginTime"], "22:30")
        self.assertEqual(changed["cycles"], "0,0,0,0,0,1,1")
        self.assertEqual(changed["endTime"], "07:00")
        self.assertEqual(changed["percent"], 90)

    def test_days_preset_recognizes_one_shot(self) -> None:
        self.assertEqual(charging.days_preset({"cycles": "0,0,0,0,0,0,0"}), "once")
        self.assertEqual(charging.days_preset({"cycles": "1,1,1,1,1,1,1"}), "daily")
        self.assertIsNone(charging.days_preset({"cycles": "1,0,1,0,0,0,0"}))

    def test_days_infer_one_shot_or_repeat(self) -> None:
        once = charging.apply_charging_plan_changes(self.base_plan(), days=[])
        self.assertEqual(once["circulation"], 0)
        self.assertEqual(once["cycles"], "0,0,0,0,0,0,0")
        repeat = charging.apply_charging_plan_changes(
            self.base_plan(), days=[1, 2, 3]
        )
        self.assertEqual(repeat["circulation"], 1)
        explicit = charging.apply_charging_plan_changes(
            self.base_plan(), days=[1, 2, 3], mode="once"
        )
        self.assertEqual(explicit["circulation"], 0)

    def test_payload_uses_cmd190_field_names(self) -> None:
        payload = charging.build_charging_plan_payload(self.base_plan())
        self.assertEqual(
            payload,
            {
                "chargeEnable": 1,
                "chargesoc": 90,
                "circulation": 1,
                "cycles": "1,1,1,1,1,0,0",
                "endtime": "07:00",
                "recharge": 0,
                "starttime": "23:00",
            },
        )

    def test_incomplete_plan_uses_per_field_defaults(self) -> None:
        payload, defaulted = charging.build_charging_plan_write(
            {"isEnable": 1, "percent": 80, "beginTime": "20:16"}
        )
        self.assertEqual(
            payload,
            {
                "chargeEnable": 1,
                "chargesoc": 80,
                "circulation": 0,
                "cycles": "1,2,3,4,5,6,7",
                "endtime": "08:00",
                "recharge": 0,
                "starttime": "20:16",
            },
        )
        self.assertEqual(defaulted, ["endTime", "cycles", "circulation", "recharge"])

    def test_empty_plan_uses_disabled_defaults(self) -> None:
        payload, defaulted = charging.build_charging_plan_write({})
        self.assertEqual(payload["chargeEnable"], 0)
        self.assertEqual(payload["chargesoc"], 100)
        self.assertEqual(payload["starttime"], "00:00")
        self.assertEqual(defaulted, [
            "isEnable", "percent", "beginTime", "endTime",
            "cycles", "circulation", "recharge",
        ])
