"""Contract tests for the targeted ``leapmotor-api`` port.

The upstream package is not a dependency. The checked-in fixture in
``tests/fixtures/leapmotor_api/contract.json`` is the offline reference for the
charge-plan payload shape and the climate-schedule wrapper. These tests fail if
the local payloads drift from the verified upstream behaviour.
"""

from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest.mock import Mock

from test_status_path_fallback import api

FIXTURE = Path(__file__).parent / "fixtures" / "leapmotor_api" / "contract.json"


class ContractFixtureTests(unittest.TestCase):
    """Keep the fixture metadata and schema intact."""

    def setUp(self) -> None:
        self.contract = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_fixture_is_attributed(self) -> None:
        self.assertEqual(self.contract["source"], "markoceri/leapmotor-api")
        self.assertTrue(self.contract["version"])
        self.assertTrue(self.contract["retrieved"])
        self.assertIn("notes", self.contract)

    def test_charge_plan_cases_are_complete(self) -> None:
        for name, case in self.contract["charge_plan"].items():
            with self.subTest(case=name):
                self.assertIn("expected_payload", case)
                self.assertEqual(
                    set(case["expected_payload"]),
                    {
                        "chargeEnable",
                        "chargesoc",
                        "circulation",
                        "cycles",
                        "endtime",
                        "recharge",
                        "starttime",
                    },
                )

    def test_climate_schedule_wrapper_is_documented(self) -> None:
        climate = self.contract["climate_schedule"]
        self.assertEqual(climate["wrapper_key"], "controls")
        self.assertIn("start_time", climate["entry_keys"])
        self.assertIn("days", climate["entry_keys"])


class ChargePlanContractTests(unittest.TestCase):
    """Compare local cmdId 190 payloads with the upstream contract."""

    def setUp(self) -> None:
        self.contract = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.client = api.LeapmotorApiClient(username="synthetic", password="synthetic")
        self.addCleanup(self.client.close)
        self.client._find_vehicle_by_vin = Mock(
            return_value=api.Vehicle("SYNTHETIC", None, "B10", None, False)
        )
        self.client.get_vehicle_status = Mock(return_value={"data": {}})
        self.client._remote_control_raw = Mock(return_value={"code": 0})

    def _sent_payload(self) -> dict[str, object]:
        return json.loads(
            self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        )

    def _assert_case(self, name: str) -> None:
        case = self.contract["charge_plan"][name]
        self.client.get_charge_schedule = Mock(return_value=case["schedule"])
        self.client.set_charge_limit("SYNTHETIC", case["requested_soc"])
        self.assertEqual(self._sent_payload(), case["expected_payload"])
        self.assertEqual(
            self.client._remote_control_raw.call_args.kwargs["cmd_id"], "190"
        )

    def test_enabled_partial_schedule_preserves_starttime(self) -> None:
        self._assert_case("enabled_partial_schedule")

    def test_full_schedule_is_preserved(self) -> None:
        self._assert_case("full_schedule")

    def test_no_schedule_uses_disabled_defaults(self) -> None:
        self._assert_case("no_schedule")

    def test_set_charge_schedule_payload(self) -> None:
        case = self.contract["charge_plan"]["set_charge_schedule_full"]
        self.client.get_charge_schedule = Mock(return_value={})
        inp = case["input"]
        self.client.set_charging_schedule(
            "SYNTHETIC",
            enabled=inp["enabled"],
            soc_limit=inp["soc_limit"],
            start_time=inp["start_time"],
            end_time=inp["end_time"],
            cycles=inp["cycles"],
            mode="once" if inp["circulation"] == 0 else "repeat",
            recharge=inp["recharge"],
        )
        self.assertEqual(self._sent_payload(), case["expected_payload"])


class ClimateScheduleContractTests(unittest.TestCase):
    """Pin the climate schedule wrapper and entry keys."""

    def setUp(self) -> None:
        self.contract = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.client = api.LeapmotorApiClient(username="synthetic", password="synthetic")
        self.addCleanup(self.client.close)
        self.client._find_vehicle_by_vin = Mock(
            return_value=api.Vehicle("SYNTHETIC", None, "T03", None, False)
        )
        self.client.get_climate_schedule = Mock(return_value=[])
        self.client._remote_control_raw = Mock(return_value={"code": 0})

    def test_climate_schedule_uses_controls_wrapper(self) -> None:
        self.client.set_climate_schedule(
            "SYNTHETIC",
            start_time="2026-12-01 07:30",
            days=[3, 4],
            enabled=True,
        )
        raw = self.client._remote_control_raw.call_args.kwargs["cmd_content"]
        payload = json.loads(raw)
        self.assertEqual(set(payload), {self.contract["climate_schedule"]["wrapper_key"]})
        entry = payload["controls"][0]
        for key in self.contract["climate_schedule"]["entry_keys"]:
            self.assertIn(key, entry)
        self.assertEqual(entry["days"], [3, 4])
        self.assertEqual(entry["on"], "1")
        self.assertEqual(entry["start_time"], "2026-12-01 07:30:00")


if __name__ == "__main__":
    unittest.main()
