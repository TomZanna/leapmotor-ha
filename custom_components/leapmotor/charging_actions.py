"""Remote-action definitions shared by charging entities and services."""

from __future__ import annotations

from .const import (
    REMOTE_CTL_CHARGE_START,
    REMOTE_CTL_CHARGE_STOP,
    REMOTE_CTL_HEALTHY_CHARGING_OFF,
    REMOTE_CTL_HEALTHY_CHARGING_ON,
)
from .remote_helpers import RemoteActionSpec

CHARGE_START_ACTION = RemoteActionSpec(
    action=REMOTE_CTL_CHARGE_START,
    translation_key="charging",
    icon="mdi:ev-station",
    method_name="start_charging",
    service_name=REMOTE_CTL_CHARGE_START,
)

CHARGE_STOP_ACTION = RemoteActionSpec(
    action=REMOTE_CTL_CHARGE_STOP,
    translation_key="charging",
    icon="mdi:ev-station",
    method_name="stop_charging",
    service_name=REMOTE_CTL_CHARGE_STOP,
)

HEALTHY_CHARGING_ON_ACTION = RemoteActionSpec(
    action=REMOTE_CTL_HEALTHY_CHARGING_ON,
    translation_key="healthy_charging",
    icon="mdi:battery-heart-variant",
    method_name="set_healthy_charging",
    service_name=REMOTE_CTL_HEALTHY_CHARGING_ON,
)

HEALTHY_CHARGING_OFF_ACTION = RemoteActionSpec(
    action=REMOTE_CTL_HEALTHY_CHARGING_OFF,
    translation_key="healthy_charging",
    icon="mdi:battery-heart-variant",
    method_name="set_healthy_charging",
    service_name=REMOTE_CTL_HEALTHY_CHARGING_OFF,
)

CHARGING_SCHEDULE_ACTION = RemoteActionSpec(
    action="set_charging_schedule",
    translation_key="charging_schedule",
    icon="mdi:calendar-clock",
    method_name="set_charging_schedule",
    service_name="set_charging_schedule",
)
