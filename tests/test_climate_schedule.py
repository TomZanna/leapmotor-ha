"""Offline tests for climate schedules and air-position codes."""

from __future__ import annotations

import importlib.util
import json
from datetime import time
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

from test_status_path_fallback import api

MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "leapmotor"
    / "climate_helpers.py"
)
SPEC = importlib.util.spec_from_file_location("leapmotor_climate_schedule_helpers", MODULE_PATH)
assert SPEC and SPEC.loader
climate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = climate
SPEC.loader.exec_module(climate)


class ClimateScheduleHelperTests(unittest.TestCase):
    """Validate weekday/time/state helpers for the app's climate schedule."""

    def test_day_presets_use_sunday_zero_mapping(self) -> None:
        self.assertEqual(climate.climate_schedule_day_preset([0, 1, 2, 3, 4, 5, 6]), "daily")
        self.assertEqual(climate.climate_schedule_day_preset([1, 2, 3, 4, 5]), "weekdays")
        self.assertEqual(climate.climate_schedule_day_preset([0, 6]), "weekends")
        self.assertIsNone(climate.climate_schedule_day_preset([3, 4]))
        self.assertEqual(climate.climate_schedule_day_preset([]), "once")

    def test_time_parsing_and_formatting(self) -> None:
        self.assertEqual(
            climate.climate_schedule_time("2026-12-01 07:30:00"), time(7, 30)
        )
        self.assertEqual(climate.climate_schedule_time("07:30"), time(7, 30))
        self.assertIsNone(climate.climate_schedule_time(None))
        self.assertIsNone(climate.climate_schedule_time("25:00"))
        self.assertEqual(
            climate.format_climate_schedule_start(
                time(8, 15), "2026-12-01 07:30:00"
            ),
            "2026-12-01 08:15:00",
        )

    def test_state_and_write_kwargs_preserve_entry_fields(self) -> None:
        entry = {
            "set_id": "abc",
            "on": "1",
            "start_time": "2026-12-01 07:30:00",
            "days": [3, 4],
            "wshld": "3",
            "mode": "hot",
            "operate": "auto",
            "temperature": "22",
            "windlevel": "5",
            "circle": "in",
        }
        state = climate.climate_schedule_state([entry])
        self.assertTrue(state["available"])
        self.assertIsNone(state["day_preset"])
        self.assertEqual(state["air_position"], "windshield_feet")
        self.assertEqual(state["air_position_code"], 3)

        kwargs = climate.climate_schedule_write_kwargs(
            entry, start_time="2026-12-02 08:00:00", enabled=False
        )
        self.assertEqual(kwargs["start_time"], "2026-12-02 08:00:00")
        self.assertEqual(kwargs["set_id"], "abc")
        self.assertEqual(kwargs["days"], [3, 4])
        self.assertEqual(kwargs["air_position"], 3)
        self.assertFalse(kwargs["enabled"])
        self.assertTrue(kwargs["recirculate"])
        self.assertEqual(kwargs["mode"], "hot")

    def test_nested_prepare_car_entry_exposes_scheduled_climate(self) -> None:
        entry = {
            "set_id": "p",
            "enable": True,
            "start_time": "2026-12-01 07:30:00",
            "days": [0],
            "datacontent": {
                "air_condition": {
                    "mode": "hot",
                    "temperature": "24",
                    "windlevel": "5",
                    "circle": "in",
                    "wshld": "2",
                }
            },
        }
        state = climate.climate_schedule_state([entry])
        self.assertEqual(state["mode"], "hot")
        self.assertEqual(state["temperature"], 24)
        self.assertEqual(state["fan_speed"], 5)
        self.assertEqual(state["day_preset"], None)
        self.assertTrue(state["enabled"])

    def test_write_kwargs_support_single_field_overrides(self) -> None:
        entry = {
            "set_id": "abc",
            "on": "1",
            "start_time": "2026-12-01 07:30:00",
            "days": [3, 4],
            "temperature": "22",
            "windlevel": "3",
            "mode": "cold",
            "circle": "out",
        }
        self.assertEqual(
            climate.climate_schedule_write_kwargs(
                entry, start_time="2026-12-02 08:00:00", temperature=28
            )["temperature"],
            28,
        )
        self.assertEqual(
            climate.climate_schedule_write_kwargs(
                entry, start_time="2026-12-02 08:00:00", fan_speed=6
            )["fan_speed"],
            6,
        )
        self.assertEqual(
            climate.climate_schedule_write_kwargs(
                entry, start_time="2026-12-02 08:00:00", mode="hot"
            )["mode"],
            "hot",
        )
        preserved = climate.climate_schedule_write_kwargs(
            entry, start_time="2026-12-02 08:00:00"
        )
        self.assertEqual(preserved["temperature"], 22)
        self.assertEqual(preserved["fan_speed"], 3)
        self.assertEqual(preserved["mode"], "cold")


class ClimateScheduleWriteTests(unittest.TestCase):
    """Ensure full-state writes update by set_id instead of wiping entries."""

    def setUp(self) -> None:
        self.client = api.LeapmotorApiClient(username="synthetic", password="synthetic")
        self.addCleanup(self.client.close)
        self.client._find_vehicle_by_vin = Mock(
            return_value=api.Vehicle("SYNTHETIC", None, "B10", None, False)
        )
        self.client._remote_control_raw = Mock(return_value={"code": 0})

    def _sent_controls(self) -> list[dict[str, object]]:
        raw = self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        return json.loads(raw)["controls"]

    def test_updates_one_entry_by_set_id(self) -> None:
        existing = [
            {"set_id": "a", "on": "1", "start_time": "2026-12-01 07:00:00",
             "days": [1], "mode": "cold", "operate": "manual",
             "temperature": "22", "windlevel": "3", "circle": "out", "wshld": "0"},
            {"set_id": "b", "on": "0", "start_time": "2026-12-01 18:00:00",
             "days": [], "mode": "hot", "operate": "manual",
             "temperature": "24", "windlevel": "4", "circle": "out", "wshld": "4"},
        ]
        self.client.get_climate_schedule = Mock(return_value=[dict(e) for e in existing])
        self.client.set_climate_schedule(
            "SYNTHETIC",
            start_time="2026-12-02 08:00",
            set_id="a",
            days=[2, 3],
            enabled=True,
        )
        controls = self._sent_controls()
        self.assertEqual(len(controls), 2)
        self.assertEqual(controls[0]["set_id"], "a")
        self.assertEqual(controls[0]["days"], [2, 3])
        self.assertEqual(controls[0]["start_time"], "2026-12-02 08:00:00")
        self.assertEqual(controls[1]["set_id"], "b")

    def test_appends_when_set_id_is_new(self) -> None:
        self.client.get_climate_schedule = Mock(
            return_value=[{"set_id": "a", "on": "1",
                           "start_time": "2026-12-01 07:00:00"}]
        )
        self.client.set_climate_schedule(
            "SYNTHETIC", start_time="2026-12-02 08:00", set_id="new"
        )
        controls = self._sent_controls()
        self.assertEqual([entry["set_id"] for entry in controls], ["a", "new"])

    def test_replace_all_keeps_legacy_semantics(self) -> None:
        self.client.get_climate_schedule = Mock(return_value=[{"set_id": "a"}])
        self.client.set_climate_schedule(
            "SYNTHETIC", start_time="2026-12-02 08:00", replace_all=True
        )
        self.assertEqual(len(self._sent_controls()), 1)

    def test_air_position_is_written_as_raw_code(self) -> None:
        self.client.get_climate_schedule = Mock(return_value=[])
        self.client.set_climate_schedule(
            "SYNTHETIC",
            start_time="2026-12-02 08:00",
            air_position="windshield",
        )
        entry = self._sent_controls()[0]
        self.assertEqual(entry["wshld"], "4")
        self.assertEqual(entry["position"], "all")

    def test_climate_schedule_falls_back_to_prepare_car_command(self) -> None:
        self.client.get_climate_schedule = Mock(return_value=None)
        self.client.get_prepare_car_schedule = Mock(return_value=[])
        self.client.set_prepare_car_schedule = Mock(return_value={"code": 0})
        self.client.set_climate_schedule(
            "SYNTHETIC", start_time="2026-12-02 08:00", enabled=True
        )
        self.client.set_prepare_car_schedule.assert_called_once()
        self.assertEqual(
            self.client.set_prepare_car_schedule.call_args.kwargs["start_time"],
            "2026-12-02 08:00",
        )

    def test_remove_climate_schedule_preserves_others(self) -> None:
        self.client.get_climate_schedule = Mock(
            return_value=[{"set_id": "a"}, {"set_id": "b"}]
        )
        self.client.remove_climate_schedule("SYNTHETIC", "a")
        controls = self._sent_controls()
        self.assertEqual([entry["set_id"] for entry in controls], ["b"])


if __name__ == "__main__":
    unittest.main()

