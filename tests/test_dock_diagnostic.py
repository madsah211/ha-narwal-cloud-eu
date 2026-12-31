"""Synthetic base broadcasts only. Never connect to a broker or start a robot."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
from datetime import datetime
from unittest.mock import AsyncMock, patch

from test_coordinator import API, COORDINATOR, PROTOCOL

KEY = "dock_contact_field11"
FULL = bytes.fromhex("15 00 00 c8 42")  # fixed32 field 2: 100.0
LOW = bytes.fromhex("15 00 00 92 42")  # fixed32 field 2: 73.0
PRIVATE = b"\x6a\x07PRIVATE"  # length-delimited field 13: never expose it


def test_contact_field() -> None:
    cases = [
        (b"", "absent"), (b"\x58\x00", 0), (b"\x58\x01", 1),
        (b"\x58\x02", 2), (b"\x58\x03", 3), (b"\x58\x07", 7),
        (b"\x58\x80\x02", "out_of_range"),
        (b"\x58\x01\x58\x02", "invalid"), (b"\x5a\x01X", "invalid"),
        (b"\x58\x03\x5a\x00", "invalid"),
        (b"\x1a\x02\x58\x02", "absent"),  # nested field 11 is unrelated
    ]
    for suffix, expected in cases:
        result = PROTOCOL.parse_base_status_response(FULL + PRIVATE + suffix)
        assert result == {"battery_percentage": 100, KEY: expected}, (suffix, result)
    for payload in (b"\x58\x03", FULL + b"\x58", bytes.fromhex("15 00 00 ca 42 58 02")):
        try:
            PROTOCOL.parse_base_status_response(payload)
        except ValueError:
            continue
        raise AssertionError("Invalid packet or missing/invalid battery accepted")


def load_vacuum():
    def stub(name, **attrs):
        module = types.ModuleType(name)
        vars(module).update(attrs)
        sys.modules[name] = module

    features = types.SimpleNamespace(STATE=1, PAUSE=2, START=4, STOP=8,
                                     RETURN_HOME=16, FAN_SPEED=32, CLEAN_AREA=64)
    activities = types.SimpleNamespace(ERROR="error", RETURNING="returning", PAUSED="paused",
                                      IDLE="idle", DOCKED="docked", CLEANING="cleaning")
    stub("homeassistant.components")
    stub("homeassistant.components.vacuum", VacuumActivity=activities, Segment=object,
         StateVacuumEntity=type("Vacuum", (), {}), VacuumEntityFeature=features)
    stub("homeassistant.components.select", SelectEntity=type("Select", (), {}))
    stub("homeassistant.components.sensor", SensorEntity=type("Sensor", (), {}),
         SensorDeviceClass=types.SimpleNamespace(ENUM="enum", BATTERY="battery", DURATION="duration"),
         SensorStateClass=types.SimpleNamespace(MEASUREMENT="measurement"))
    stub("homeassistant.const", PERCENTAGE="%", UnitOfTime=types.SimpleNamespace(HOURS="h"))
    sys.modules["homeassistant.core"].callback = lambda f: f
    stub("homeassistant.config_entries", ConfigEntry=object)
    stub("homeassistant.helpers.device_registry", DeviceInfo=object)
    stub("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
    sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = COORDINATOR.DataUpdateCoordinator
    return importlib.import_module("narwal_cloud.vacuum").NarwalCloudVacuum


async def test_poll_to_entity(vacuum, product_id: str) -> None:
    client = types.SimpleNamespace(access_token="test", client_uuid="test",
        async_get_device_info=AsyncMock(return_value={}),
        async_get_broker_url=AsyncMock(return_value="offline"),
        async_get_consumables=AsyncMock(return_value=[]), async_get_work_status=AsyncMock())
    client.async_get_base_status = types.MethodType(API.NarwalCloudClient.async_get_base_status, client)
    c = COORDINATOR.NarwalCloudCoordinator(object(), client, "test", product_id)
    c._map_updated_at = datetime.now().astimezone()
    entity = vacuum.__new__(vacuum)
    entity.coordinator = c
    sensor = importlib.import_module("narwal_cloud.sensor").NarwalStatusSensor
    movement = sensor(c, "movement_status")
    cleaning = sensor(c, "cleaning_status")
    movement.coordinator = cleaning.coordinator = c
    replay = []
    cases = [
        # Packet, contact, cloud overrides, activity, displayed in_station, movement.
        (FULL + PRIVATE + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (FULL + b"\x58\x01", 1, {}, "idle", False, "idle"),
        (FULL + b"\x58\x02", 2, {}, "docked", True, "docked"),
        # Both removal sequences and a contact change without undocking.
        (FULL + b"\x58\x03", 3, {}, "docked", True, "docked"),
        (FULL + b"\x58\x01", 1, {}, "idle", False, "idle"),
        (FULL + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (FULL + b"\x58\x03", 3, {}, "docked", True, "docked"),
        (FULL + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (FULL + b"\x58\x03", 3, {}, "docked", True, "docked"),
        (FULL, "absent", {}, "idle", False, "idle"),
        (FULL + b"\x58\x03", 3, {"fault_code": 12}, "idle", False, "idle"),
        (FULL + b"\x58\x03", 3, {"station_work": True}, "idle", False, "station_work"),
        (FULL + b"\x58\x03", 3, {"pause": True}, "paused", False, "paused"),
        (FULL + b"\x58\x03", 3, {"recall": True}, "returning", False, "returning"),
        (FULL + b"\x58\x03", 3, {"free": False}, "cleaning", False, "cleaning"),
        (FULL + b"\x58\x03\x58\x02", "invalid", {}, "idle", False, "idle"),
        (FULL + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (bytes.fromhex("15 00 00 80 7f 58 02"), "no_sample", {}, "idle", False, "idle"),
        (FULL + b"\x58\x80\x02", "out_of_range", {}, "idle", False, "idle"),
        (FULL + b"\x58\x02", 2, {"fault_code": 12}, "idle", False, "idle"),
        (FULL, "absent", {"in_station": True}, "docked", True, "docked"),
        (FULL + b"\x58\x00", 0, {}, "idle", False, "idle"),
        (FULL + b"\x58\x02\x58\x02", "invalid", {}, "idle", False, "idle"),
        (FULL + b"\x58\x02", 2, {"station_work": True}, "idle", False, "station_work"),
        (FULL + b"\x58\x02", 2, {"fault": True}, "error", False, "error"),
        (FULL + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (FULL + b"\x58", "no_sample", {}, "idle", False, "idle"),
        (FULL + b"\x58\x01", 1, {"in_station": True}, "docked", True, "docked"),
        (FULL + b"\x58\x02", 2, {"free": False}, "cleaning", False, "cleaning"),
        (FULL + b"\x58\x03", 3, {"fault": True}, "error", False, "error"),
        (FULL + b"\x58\x02", 2, {"pause": True}, "paused", False, "paused"),
        (FULL + b"\x58\x02", 2, {"recall": True}, "returning", False, "returning"),
        (FULL + b"\x58\x02", 2, {"in_station": True, "fault": True}, "error", True, "error"),
        (FULL + b"\x58\x02", 2, {"in_station": True, "recall": True}, "returning", True, "returning"),
        (FULL + b"\x58\x02", 2, {"in_station": True, "pause": True}, "paused", True, "paused"),
        (LOW + b"\x58\x02", 2, {}, "docked", True, "docked"),
        (LOW + b"\x58\x02", 2, {"in_station": True}, "docked", True, "charging"),
        (LOW + b"\x58\x03", 3, {}, "docked", True, "docked"),
        *((battery + bytes([0x58, code]), code, {flag: True}, "docked", True, "charging")
          for code in (2, 3) for battery in (FULL, LOW) for flag in ("charging", "charge", "is_charging")),
        *((FULL, "absent", {"in_station": True, flag: True}, "docked", True, "charging")
          for flag in ("charging", "charge", "is_charging")),
    ]
    with patch.object(API, "async_request_base_status", new_callable=AsyncMock) as read, \
         patch.object(COORDINATOR._LOGGER, "warning") as warn, \
         patch.object(API, "async_publish_task_command", new_callable=AsyncMock) as send:
        for i, (packet, expected, override, activity, displayed, moving) in enumerate(cases, 1):
            status = {"online": True, "free": True, "in_station": False, **override}
            client.async_get_work_status.return_value = status
            read.return_value = (packet, None)
            c.data = await c._async_update_data()
            assert read.await_count == i and client.async_get_broker_url.await_count == i
            assert read.await_args.kwargs["capture_display"] == (not status["free"] and not status["in_station"])
            attrs = entity.extra_state_attributes
            assert attrs[KEY] == expected and "PRIVATE" not in repr(attrs)
            assert entity.activity == activity, (i, expected, entity.activity, activity)
            assert attrs["in_station"] is displayed, (i, attrs["in_station"], displayed)
            assert c.data["status"]["in_station"] is status["in_station"]
            assert movement.native_value == moving, (i, movement.native_value, moving)
            assert cleaning.native_value == ("stopped" if moving in ("charging", "docked", "idle") else moving)
            replay.append(entity.activity)
            assert KEY not in c.data["status"]
            battery = None if expected == "no_sample" else (73 if packet.startswith(LOW) else 100)
            assert c.data["status"].get("battery_percentage") == battery
        assert warn.call_count == 2
        send.assert_not_called()
    assert replay[:3] == ["docked", "idle", "docked"]
    assert replay[3:6] == replay[:3]
    assert replay[5:9] == ["docked"] * 4 and replay[9] == "idle"
    print(f"{len(cases)} polls: {replay[:10]}, no extra reads or task commands")
    idle = {"online": True, "free": True, "in_station": False, "battery_percentage": 73}
    # A model name or cloud ID is neither required nor sufficient.
    for contact in (None, True, "no_sample", "2", "3", 2.0, 3.0, 0, 1, 2, 3, 7):
        c.data = {"status": idle.copy(), KEY: contact}
        dock = type(contact) is int and contact in (2, 3)
        assert entity.activity == movement.native_value == ("docked" if dock else "idle")
        assert entity.extra_state_attributes["in_station"] is dock
        assert c.data["status"] == idle and cleaning.native_value == "stopped"
        c.data["status"]["in_station"] = True
        assert entity.activity == "docked" and movement.native_value == "charging"
    for code in (2, 3):
        for missing, expected in (("online", "idle"), ("free", "cleaning"), ("in_station", "idle")):
            c.data = {"status": idle.copy(), KEY: code}
            del c.data["status"][missing]
            assert entity.activity == movement.native_value == expected
            assert not entity.extra_state_attributes["in_station"]
        c.data = {"status": {**idle, "online": False}, KEY: code}
        assert entity.activity == movement.native_value == "idle"


if __name__ == "__main__":
    test_contact_field()
    vacuum = load_vacuum()
    profiles = ("cUlfJN5JYP", "YJCC012", "tPQJmoIbEC", "OlkUn3oUCu", "hEA7OEshlx", "unknown")
    for profile in profiles:
        asyncio.run(test_poll_to_entity(vacuum, profile))
    print(f"{len(profiles)} offline identifiers; same display rule and legacy fallback")
    print("Dock diagnostic tests passed")
