"""Offline payload regressions for the curated climate entity."""

from __future__ import annotations

import unittest
from unittest.mock import Mock

from test_status_path_fallback import api


class ClimatePayloadTests(unittest.TestCase):
    """Validate the cmdId 170 payload shared by the climate entity and service."""

    def test_default_payload_is_face_and_wshld_off(self) -> None:
        payload = api._build_climate_payload(
            temperature=None,
            mode=None,
            windlevel=None,
            circle=None,
            operate="manual",
        )
        self.assertEqual(
            payload,
            {
                "circle": "out",
                "mode": "nohotcold",
                "operate": "manual",
                "position": "all",
                "temperature": "24",
                "windlevel": "4",
                "wshld": "0",
            },
        )

    def test_face_and_windshield_are_mutually_exclusive_fields(self) -> None:
        face = api._build_climate_payload(
            temperature=24,
            mode="cold",
            windlevel=4,
            circle="in",
            operate="manual",
            air_direction="face",
        )
        windshield = api._build_climate_payload(
            temperature=24,
            mode="cold",
            windlevel=4,
            circle="in",
            operate="manual",
            air_direction="windshield",
        )
        self.assertEqual((face["position"], face["wshld"]), ("all", "0"))
        self.assertEqual(
            (windshield["position"], windshield["wshld"]), ("wshld", "4")
        )

    def test_all_air_position_codes(self) -> None:
        expected = {
            "face": ("all", "0"),
            "face_feet": ("all", "1"),
            "feet": ("all", "2"),
            "windshield_feet": ("wshld", "3"),
            "windshield": ("wshld", "4"),
        }
        for name, fields in expected.items():
            with self.subTest(name=name):
                payload = api._build_climate_payload(
                    temperature=24,
                    mode="cold",
                    windlevel=4,
                    circle="out",
                    operate="manual",
                    air_position=name,
                )
                self.assertEqual((payload["position"], payload["wshld"]), fields)

    def test_wind_alias_maps_to_vent(self) -> None:
        payload = api._build_climate_payload(
            temperature=25,
            mode="wind",
            windlevel=3,
            circle="out",
            operate="manual",
        )
        self.assertEqual(payload["mode"], "nohotcold")

    def test_unknown_air_direction_is_rejected(self) -> None:
        with self.assertRaisesRegex(api.LeapmotorApiError, "air direction"):
            api._build_climate_payload(
                temperature=24,
                mode="cold",
                windlevel=4,
                circle="out",
                operate="manual",
                air_direction="unsupported",
            )


class SetClimateTests(unittest.TestCase):
    """Ensure the service and climate entity reach the expected cmd content."""

    def setUp(self) -> None:
        self.client = api.LeapmotorApiClient(username="synthetic", password="synthetic")
        self.addCleanup(self.client.close)
        self.client._remote_control = Mock(return_value={"code": 0})

    def _sent_payload(self) -> dict[str, str]:
        return self.client._remote_control.call_args.kwargs["cmd_content"]

    def test_explicit_windshield_direction(self) -> None:
        self.client.set_climate(
            "SYNTHETIC",
            mode="hot",
            temperature=26,
            fan_speed=7,
            recirculate=True,
            air_direction="windshield",
        )
        payload = self._sent_payload()
        self.assertEqual(payload["mode"], "hot")
        self.assertEqual(payload["temperature"], "26")
        self.assertEqual(payload["windlevel"], "7")
        self.assertEqual(payload["circle"], "in")
        self.assertEqual(payload["position"], "wshld")
        self.assertEqual(payload["wshld"], "4")

    def test_explicit_face_direction(self) -> None:
        self.client.set_climate(
            "SYNTHETIC",
            mode="cold",
            temperature=18,
            fan_speed=1,
            recirculate=False,
            air_direction="face",
        )
        payload = self._sent_payload()
        self.assertEqual(payload["position"], "all")
        self.assertEqual(payload["wshld"], "0")

    def test_legacy_windshield_bool_still_selects_windshield(self) -> None:
        self.client.set_climate(
            "SYNTHETIC",
            mode="cold",
            windshield_defrost=True,
        )
        payload = self._sent_payload()
        self.assertEqual(payload["position"], "wshld")
        self.assertEqual(payload["wshld"], "4")

    def test_internal_payload_accepts_feet_position(self) -> None:
        self.client.set_climate(
            "SYNTHETIC",
            mode="cold",
            air_position="feet",
        )
        payload = self._sent_payload()
        self.assertEqual(payload["position"], "all")
        self.assertEqual(payload["wshld"], "2")

    def test_unknown_direction_is_rejected_before_remote_call(self) -> None:
        with self.assertRaisesRegex(api.LeapmotorApiError, "air direction"):
            self.client.set_climate(
                "SYNTHETIC",
                mode="cold",
                air_direction="unsupported",
            )
        self.client._remote_control.assert_not_called()


if __name__ == "__main__":
    unittest.main()
