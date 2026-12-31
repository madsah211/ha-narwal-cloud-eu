"""Minimal MQTT 5 command transport for Narwal Cloud."""

from __future__ import annotations

import asyncio
import logging
import ssl
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlparse

from .const import MANUAL_PRODUCT_IDS, Z10_PRODUCT_IDS, Z_ULTRA_PRODUCT_ID
from .protocol import (
    NarwalMap, decode_fields, read_varint, unwrap_transport, verify_ultra_map, verify_ultra_status,
)

_LOGGER = logging.getLogger(__name__)

# Home Assistant dispatches on one event loop. Never queue another physical
# start behind an in-flight one, even across config entries for the same robot.
_PENDING_STARTS: dict[tuple[str, str], asyncio.Task[Any]] = {}


class NarwalMqttError(Exception):
    """The Narwal broker rejected or failed a command connection."""


def _varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("Cannot encode a negative unsigned integer")
    output = bytearray()
    while True:
        encoded = value % 128
        value //= 128
        if value:
            encoded |= 0x80
        output.append(encoded)
        if not value:
            return bytes(output)


def _field(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return len(encoded).to_bytes(2, "big") + encoded


def _protobuf_string(field_number: int, value: str) -> bytes:
    encoded = value.encode("utf-8")
    return _varint((field_number << 3) | 2) + _varint(len(encoded)) + encoded


def _protobuf_varint(field_number: int, value: int) -> bytes:
    return _varint(field_number << 3) + _varint(value)


def _protobuf_message(field_number: int, value: bytes) -> bytes:
    return _varint((field_number << 3) | 2) + _varint(len(value)) + value


def _task_payload(
    client_uuid: str,
    response_topic: str,
    command_body: bytes = b"",
    *,
    request_id: str | None = None,
) -> bytes:
    response = (
        _protobuf_string(1, response_topic)
        + _protobuf_string(2, request_id or str(uuid.uuid4()))
    )
    protobuf = (
        _protobuf_string(1, client_uuid)
        + _protobuf_string(2, client_uuid)
        + _varint((5 << 3) | 2)
        + _varint(len(response))
        + response
    )
    # Narwal frames the common request header, then appends the command-specific
    # protobuf body outside that declared header length.
    return b"\x01" + _varint(len(protobuf)) + protobuf + command_body


def _easy_clean_body(
    room_ids: list[int],
    mode: int = 1,
    suction: int = 2,
    humidity: int = 2,
    cycles: int = 1,
    room_templates: dict[int, bytes] | None = None,
    require_room_templates: bool = False,
) -> bytes:
    """Build a room plan using fields verified against all five app modes."""
    if mode not in range(1, 6):
        raise ValueError(f"Unsupported Narwal cleaning mode: {mode}")
    if suction not in range(1, 4) or humidity not in range(1, 4):
        raise ValueError("Narwal suction and humidity must be between 1 and 3")
    if cycles not in range(1, 4):
        raise ValueError("Narwal cleaning cycles must be between 1 and 3")
    if require_room_templates:
        validate_start_rooms(room_ids)
    if require_room_templates and (
        not room_ids
        or mode != 1
        or any(room_id not in (room_templates or {}) for room_id in room_ids)
    ):
        raise ValueError(
            "Narwal room template unavailable; cleaning was not started"
        )

    body = _protobuf_varint(1, mode) + _protobuf_varint(2, 1)
    for room_id in room_ids:
        if mode == 1 and room_templates and room_id in room_templates:
            body += _protobuf_message(3, room_templates[room_id])
            continue
        room = _protobuf_varint(1, room_id)
        if mode == 1:
            settings = (
                _protobuf_varint(1, 2)
                + _protobuf_varint(2, 1)
                + _protobuf_varint(3, 2)
                + _protobuf_varint(4, 1)
            )
            room += _protobuf_varint(2, 3) + _protobuf_message(6, settings)
        elif mode == 2:
            settings = _protobuf_varint(1, suction) + _protobuf_varint(2, cycles)
            room += _protobuf_varint(2, 1) + _protobuf_message(4, settings)
        elif mode == 3:
            settings = (
                _protobuf_varint(1, 1)
                + _protobuf_varint(2, cycles)
                + _protobuf_varint(3, humidity)
            )
            room += _protobuf_varint(2, 1) + _protobuf_message(5, settings)
        elif mode == 4:
            settings = (
                _protobuf_varint(1, suction)
                + _protobuf_varint(2, cycles)
                + _protobuf_varint(3, humidity)
                + _protobuf_varint(4, cycles)
            )
            room += _protobuf_varint(2, 1) + _protobuf_message(6, settings)
        else:
            vacuum = (
                _protobuf_varint(1, suction) + _protobuf_varint(2, cycles)
            )
            mop = (
                _protobuf_varint(1, 1)
                + _protobuf_varint(2, cycles)
                + _protobuf_varint(3, humidity)
            )
            settings = _protobuf_message(1, vacuum) + _protobuf_message(2, mop)
            room += _protobuf_varint(2, 1) + _protobuf_message(7, settings)
        body += _protobuf_message(3, room)
    return body


def validate_start_rooms(room_ids: list[int] | None) -> None:
    """Never pass invalid saved-map room identifiers to the unsigned encoder."""
    if not room_ids:
        raise ValueError("Narwal start_clean requires at least one room ID")
    if any(type(room) is not int or not 0 < room < 2**64 for room in room_ids):
        raise ValueError("Narwal requires positive 64-bit integer room IDs")
    if len(set(room_ids)) != len(room_ids):
        raise ValueError("Narwal requires unique room IDs")


def _start_clean_body(
    room_ids: list[int],
    *,
    map_id: int,
    mode: int,
    product_id: str = "",
    suction: int = 2,
    humidity: int = 2,
    cycles: int = 1,
) -> bytes:
    """Build the CleanTask shape used by newer Narwal firmware."""
    ultra = product_id == Z_ULTRA_PRODUCT_ID
    if ultra:
        if any(type(n) is not int for n in (mode, map_id, suction, humidity, cycles)):
            raise ValueError("Invalid Z Ultra settings")
        if cycles not in (1, 2):
            raise ValueError("Choose one or two passes for Z Ultra")
        if map_id >= 2**31 or len(room_ids) > 250:
            raise ValueError("Invalid Z Ultra map or selection")
    if map_id <= 0:
        raise ValueError("Narwal start_clean requires a current map ID")
    validate_start_rooms(room_ids)
    if ultra and any(rid >= 2**31 for rid in room_ids):
        raise ValueError("Invalid Z Ultra room ID")
    if mode not in range(2, 6):
        raise ValueError("Narwal start_clean supports cleaning modes 2 through 5")
    if suction not in range(1, 4) or humidity not in range(1, 4):
        raise ValueError("Narwal suction and humidity must be between 1 and 3")
    if cycles not in range(1, 4):
        raise ValueError("Narwal cleaning cycles must be between 1 and 3")

    pass_fields = {
        2: (5,),
        3: (6,),
        4: (7,),
        5: (5, 6),
    }
    items = b""
    for sequence, room_id in enumerate(room_ids, start=1):
        zone = _protobuf_varint(1, 1) + _protobuf_varint(2, room_id)
        parameters = _protobuf_varint(1, mode)
        if not ultra or mode != 3:
            parameters += _protobuf_varint(2, suction)
        if not ultra:
            parameters += _protobuf_varint(3, 1)
        if not ultra or mode != 2:
            parameters += _protobuf_varint(4, humidity)
        for field_number in pass_fields[mode]:
            parameters += _protobuf_varint(field_number, cycles)
        item = (
            _protobuf_message(1, zone)
            + _protobuf_message(2, parameters)
            + _protobuf_varint(3, sequence)
        )
        items += _protobuf_message(2, item)
    # CleanTask.taskType and CleanParam.mode use different enums. Only the
    # reported Z10's single-function jobs opt in; preserve combined job bytes.
    task_type = mode
    if product_id == "tPQJmoIbEC":
        task_type = {2: 1, 3: 2}.get(mode, mode)
    elif ultra:
        task_type = {2: 1, 3: 2, 4: 4, 5: 3}[mode]
    task = (
        _protobuf_varint(1, map_id)
        + items
        + (b"" if ultra else _protobuf_message(3, b""))
        + _protobuf_varint(5, task_type)
    )
    return _protobuf_message(1, task)


def uses_start_clean(product_id: str, mode: int) -> bool:
    """Return whether this model needs the newer CleanTask command path."""
    return product_id in MANUAL_PRODUCT_IDS and mode in range(2, 6)


@contextmanager
def start_guard(product_id: str, device_id: str, mode: int) -> Iterator[None]:
    """Reserve model-specific cleaning starts across modes; zero denotes a non-start."""
    if product_id not in MANUAL_PRODUCT_IDS or mode == 0:
        yield
        return
    key = (product_id, device_id)
    task = asyncio.current_task()
    if task is None:
        raise NarwalMqttError("No task for cleaning start; start not sent")
    if key in _PENDING_STARTS:
        # The same task enters via room selection, API and then MQTT.
        if _PENDING_STARTS[key] is not task:
            raise NarwalMqttError("A cleaning start is already pending; second start not sent")
        yield
        return
    _PENDING_STARTS[key] = task
    try:
        yield
    finally:
        del _PENDING_STARTS[key]


def _command_result_code(payload: bytes) -> int:
    """Require one unambiguous field-1 varint, including on rejections."""
    _, body = unwrap_transport(payload)
    results = [field for field in decode_fields(body) if field.number == 1]
    if len(results) != 1 or results[0].wire_type != 0:
        raise ValueError("Invalid command result")
    return int(results[0].value)


def _validate_command_response(payload: bytes) -> None:
    """Require Narwal's framed field-1 SUCCESS command result."""
    try:
        result_code = _command_result_code(payload)
    except ValueError as err:
        raise NarwalMqttError(
            "Narwal start sent; malformed command response; outcome unknown. "
            "Check robot status before retrying."
        ) from err
    if result_code != 1:
        raise NarwalMqttError(
            f"Narwal rejected the command with result code {result_code}"
        )


def _force_end_body() -> bytes:
    """Build the task termination body captured from the official app."""
    return _protobuf_message(2, b"\x01\x02")


_BROADCAST_TOPIC_SUFFIXES = (
    "status/robot_base_status",
    "status/working_status",
    "upgrade/upgrade_status",
    "status/download_status",
    "map/display_map",
    "status/time_line_status",
)


def _active_robot_body(duration: int = 600) -> bytes:
    """Ask the robot to publish every app broadcast for ``duration`` seconds."""
    return b"".join(
        _protobuf_message(
            1,
            _protobuf_string(1, topic_suffix)
            + _protobuf_varint(2, duration),
        )
        for topic_suffix in _BROADCAST_TOPIC_SUFFIXES
    )


def _wake_requests() -> tuple[tuple[str, bytes, bool], ...]:
    """Return the verified app-open wake sequence used before robot queries."""
    return (
        ("common/notify_app_event", _protobuf_varint(1, 1), True),
        ("common/active_robot_publish", _active_robot_body(), True),
        ("common/active_robot_publish", _protobuf_varint(1, 600), False),
        ("status/app_status_heartbeat", _protobuf_varint(1, 1), False),
        ("status/get_device_base_status", b"", True),
    )


async def _read_varint(reader: asyncio.StreamReader) -> int:
    value = 0
    multiplier = 1
    for _ in range(4):
        encoded = (await reader.readexactly(1))[0]
        value += (encoded & 0x7F) * multiplier
        if not encoded & 0x80:
            return value
        multiplier *= 128
    raise NarwalMqttError("Narwal returned an invalid MQTT packet")


def _property_end(data: bytes, pos: int) -> tuple[int, int]:
    """Return the bounds of an MQTT 5 property block, using canonical VBI."""
    size, start = read_varint(data, pos)
    if start - pos > 4 or data[pos:start] != _varint(size) or start + size > len(data):
        raise ValueError("Invalid MQTT property length")
    return start, start + size


def _check_suback(flag: int, body: bytes, packet_id: int, count: int = 1) -> None:
    """MQTT 5 §§3.8–3.9: one result per filter, in order. We request QoS 0."""
    try:
        if flag != 0x90 or body[:2] != packet_id.to_bytes(2, "big"):
            raise ValueError
        start, end = _property_end(body, 2)
        seen_reason = False
        while start < end:
            prop = body[start]
            start += 1
            if prop == 0x1F and not seen_reason:
                seen_reason = True
            elif prop != 0x26:
                raise ValueError
            for _ in range(2 if prop == 0x26 else 1):
                if start + 2 > end:
                    raise ValueError
                size = int.from_bytes(body[start:start + 2], "big")
                start += 2
                if start + size > end or "\0" in body[start:start + size].decode("utf-8"):
                    raise ValueError
                start += size
        results = body[end:]
        if len(results) != count or any(x not in (
            0, 0x80, 0x83, 0x87, 0x8F, 0x91, 0x97, 0x9E, 0xA1, 0xA2
        ) for x in results):
            raise ValueError
    except ValueError:
        raise NarwalMqttError("Invalid Narwal MQTT SUBACK; start not sent") from None
    if any(results):
        # Optional broadcasts (e.g. planning debug) are not command replies.
        if count == 1:
            raise NarwalMqttError(
                f"Narwal MQTT SUBACK rejected response subscription (0x{results[0]:02x}); start not sent"
            )
        _LOGGER.debug("Narwal MQTT SUBACK: some broadcast filters unavailable")


async def _await_start_suback(reader: asyncio.StreamReader, packet_id: int, count: int = 1) -> None:
    """The broker may start delivering publications before it grants the subscription."""
    async with asyncio.timeout(15):
        while True:
            flag = (await reader.readexactly(1))[0]
            remaining = await _read_varint(reader)
            body = await reader.readexactly(remaining)
            if flag >> 4 != 3:
                _check_suback(flag, body, packet_id, count)
                return
            # A fully buffered stream can complete readexactly without yielding.
            await asyncio.sleep(0)


def _mqtt_correlation(properties: bytes) -> bytes | None:
    """Validate MQTT 5 PUBLISH properties before trusting a Narwal echo."""
    pos = 0
    seen: set[int] = set()
    correlation = None
    while pos < len(properties):
        tag = properties[pos]
        pos += 1
        # Only Subscription Identifier and User Property may be repeated.
        if tag in seen and tag not in (0x0B, 0x26):
            raise ValueError
        seen.add(tag)
        if tag == 0x01:  # Payload Format Indicator
            if pos >= len(properties) or properties[pos] not in (0, 1):
                raise ValueError
            pos += 1
        elif tag == 0x02:  # Message Expiry Interval
            pos += 4
        elif tag == 0x0B:
            value, end = read_varint(properties, pos)
            if not value or end - pos > 4 or properties[pos:end] != _varint(value):
                raise ValueError
            pos = end
        elif tag in (0x03, 0x08, 0x09, 0x26):
            for _ in range(2 if tag == 0x26 else 1):
                if pos + 2 > len(properties):
                    raise ValueError
                size = int.from_bytes(properties[pos:pos + 2], "big")
                pos += 2
                if pos + size > len(properties):
                    raise ValueError
                if tag == 0x09:
                    correlation = properties[pos:pos + size]
                else:
                    text = properties[pos:pos + size].decode("utf-8")
                    if "\0" in text or (tag == 0x08 and (not text or "+" in text or "#" in text)):
                        raise ValueError
                pos += size
        else:
            # CONNECT omits Topic Alias Maximum (default 0); no inbound
            # alias is permitted, including a nonzero one. Reject unknowns.
            raise ValueError
        if pos > len(properties):
            raise ValueError
    return correlation


def _ultra_publish(topic: str, response: str, account: str, body: bytes) -> tuple[bytes, bytes]:
    """Z Ultra uses MQTT 5 request properties, not Narwal header field 5."""
    correlation = (_protobuf_string(1, str(uuid.uuid4())) + _protobuf_varint(3, 0)
                   + _protobuf_varint(4, int(time.time() * 1000)))
    props = b"\x08" + _field(response) + b"\x09" + len(correlation).to_bytes(2, "big") + correlation
    header = _protobuf_string(1, account) + _protobuf_string(2, account)
    payload = b"\x01" + _varint(len(header)) + header + body
    return _field(topic) + _varint(len(props)) + props + payload, correlation


def _ultra_matches(packet: bytes, correlation: bytes) -> bool:
    try:
        start, end = _property_end(packet, 2 + int.from_bytes(packet[:2], "big"))
        if _mqtt_correlation(packet[start:end]) != correlation:
            return False
        header, _ = unwrap_transport(packet[end:])
        decode_fields(header)
        _command_result_code(packet[end:])
        return True
    except ValueError:
        return False


def _echoed_bytes(message: bytes, number: int) -> bytes | None:
    """Only a single well-formed bytes field may act as an echo."""
    fields = [f for f in decode_fields(message) if f.number == number]
    if not fields:
        return None
    if len(fields) != 1 or fields[0].wire_type != 2 or not fields[0].value:
        raise ValueError
    return bytes(fields[0].value)


def _start_correlation(packet: bytes, request_id: str) -> str:
    """Check explicit echoes without assuming every firmware echoes field 5.2."""
    try:
        start, end = _property_end(packet, 2 + int.from_bytes(packet[:2], "big"))
        if _mqtt_correlation(packet[start:end]) is not None:
            return "unexpected-mqtt-id"
        header, _ = unwrap_transport(packet[end:])
        info = _echoed_bytes(header, 5)
        echoed = _echoed_bytes(info, 2) if info is not None else None
        if echoed is None:
            return "absent"
        if echoed != request_id.encode("ascii"):
            return "mismatch"
        # Reject malformed bodies without treating a real denial as noise.
        _command_result_code(packet[end:])
        return "matched"
    except ValueError:
        # The complete MQTT frame was consumed. The next frame is independent.
        return "malformed"


def _mqtt_publish_payload(packet_body: bytes) -> bytes:
    """Extract the application payload from an MQTT 5 PUBLISH packet body."""
    if len(packet_body) < 3:
        raise NarwalMqttError("Narwal returned a truncated MQTT response")
    topic_size = int.from_bytes(packet_body[:2], "big")
    position = 2 + topic_size
    if position >= len(packet_body):
        raise NarwalMqttError("Narwal returned an invalid MQTT response topic")

    # All requests and responses used here are QoS 0, so there is no packet ID.
    property_size = 0
    multiplier = 1
    for _ in range(4):
        if position >= len(packet_body):
            raise NarwalMqttError("Narwal returned invalid MQTT properties")
        encoded = packet_body[position]
        position += 1
        property_size += (encoded & 0x7F) * multiplier
        if not encoded & 0x80:
            break
        multiplier *= 128
    else:
        raise NarwalMqttError("Narwal returned invalid MQTT properties")
    position += property_size
    if position > len(packet_body):
        raise NarwalMqttError("Narwal returned truncated MQTT properties")
    return packet_body[position:]


def _mqtt_publish_topic(packet_body: bytes) -> str:
    """Extract a PUBLISH topic so interleaved responses can be ignored."""
    if len(packet_body) < 2:
        return ""
    topic_size = int.from_bytes(packet_body[:2], "big")
    if len(packet_body) < 2 + topic_size:
        return ""
    return packet_body[2 : 2 + topic_size].decode("utf-8", errors="replace")


def _is_expected_response_topic(
    actual_topic: str,
    response_topic: str,
    alternate_response_topic: str | None = None,
) -> bool:
    """Accept a command response or its model-specific broadcast fallback."""
    return actual_topic == response_topic or (
        alternate_response_topic is not None
        and actual_topic == alternate_response_topic
    )


async def _async_request_once(
    broker_url: str,
    access_token: str,
    client_uuid: str,
    product_id: str,
    device_id: str,
    topic_suffix: str,
    command_body: bytes = b"",
    *,
    response_required: bool = True,
    alternate_response_topic_suffix: str | None = None,
    response_metadata: dict[str, Any] | None = None,
    pre_publish_guard: Callable[[], None] | None = None,
) -> bytes:
    """Publish one request and return its matching response payload."""
    responses = await _async_request_sequence(
        broker_url,
        access_token,
        client_uuid,
        product_id,
        device_id,
        ((topic_suffix, command_body, response_required),),
        alternate_response_topic_suffix=alternate_response_topic_suffix,
        response_metadata=response_metadata,
        pre_publish_guard=pre_publish_guard,
    )
    return responses[0]


async def _async_request_sequence(
    broker_url: str,
    access_token: str,
    client_uuid: str,
    product_id: str,
    device_id: str,
    requests: tuple[tuple[str, bytes, bool], ...],
    capture_topic_suffix: str | None = None,
    capture_extra_topic_suffix: str | None = None,
    capture_extra_payload: dict[str, bytes] | None = None,
    alternate_response_topic_suffix: str | None = None,
    response_metadata: dict[str, Any] | None = None,
    pre_publish_guard: Callable[[], None] | None = None,
    ultra_check: Callable[[str, bytes], None] | None = None,
) -> tuple[bytes, ...]:
    """Publish requests in order over one MQTT session."""
    parsed = urlparse(broker_url)
    host = parsed.hostname
    if not host:
        raise NarwalMqttError("Narwal returned an invalid broker address")
    port = parsed.port or 8883
    client_id = f"app_{client_uuid}_{uuid.uuid4()}"

    connect_variable = (
        _field("MQTT")
        + bytes([5, 0xC2])
        + (30).to_bytes(2, "big")
        + b"\x00"
    )
    connect_payload = (
        _field(client_id) + _field(client_uuid) + _field(access_token)
    )
    connect_body = connect_variable + connect_payload
    connect_packet = b"\x10" + _varint(len(connect_body)) + connect_body

    context = ssl.create_default_context()
    writer: asyncio.StreamWriter | None = None
    guard_starts = product_id in MANUAL_PRODUCT_IDS and any(
        suffix == "clean/start_clean" and wait for suffix, _, wait in requests
    )
    guarded_start = product_id in MANUAL_PRODUCT_IDS and any(
        suffix in ("clean/start_clean", "clean/easy_clean/start") for suffix, _, _ in requests
    )
    ultra = product_id == Z_ULTRA_PRODUCT_ID
    if ultra and guarded_start and (not guard_starts or ultra_check is None):
        raise NarwalMqttError("Missing Z Ultra preflight; start not sent")
    start_written = False
    stage = "connect"
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                host,
                port,
                ssl=context,
                server_hostname=host,
            ),
            timeout=15,
        )
        stage = "CONNECT write"
        writer.write(connect_packet)
        await asyncio.wait_for(writer.drain(), timeout=15)
        stage = "CONNACK header"
        packet_type = (await asyncio.wait_for(reader.readexactly(1), timeout=15))[0] >> 4
        remaining = await asyncio.wait_for(_read_varint(reader), timeout=15)
        stage = "CONNACK body"
        body = await asyncio.wait_for(reader.readexactly(remaining), timeout=15)
        if packet_type != 2 or len(body) < 2 or body[1] != 0:
            raise NarwalMqttError("Narwal rejected the MQTT session")

        # The official app establishes these broadcast subscriptions before
        # activating the robot. Older Freo firmware does not answer get_map
        # unless this receiving session has advertised the live map/status
        # topics first.
        broadcast_suffixes = _BROADCAST_TOPIC_SUFFIXES + (
            "status/point_navi_plan_traj",
            "developer/planning_debug_info",
        )
        broadcast_subscribe_body = b"\xff\xfe\x00" + b"".join(
            _field(f"/{product_id}/{device_id}/{suffix}") + b"\x00"
            for suffix in broadcast_suffixes
        )
        broadcast_subscribe_packet = (
            b"\x82"
            + _varint(len(broadcast_subscribe_body))
            + broadcast_subscribe_body
        )
        stage = "broadcast SUBSCRIBE write"
        writer.write(broadcast_subscribe_packet)
        await asyncio.wait_for(writer.drain(), timeout=15)
        stage = "broadcast SUBACK header"
        if guard_starts or (ultra and any(r[0] == "map/get_map" for r in requests)):
            await _await_start_suback(reader, 0xFFFE, len(broadcast_suffixes))
        else:
            broadcast_flag = (await asyncio.wait_for(reader.readexactly(1), timeout=15))[0]
            remaining = await asyncio.wait_for(_read_varint(reader), timeout=15)
            stage = "broadcast SUBACK body"
            await asyncio.wait_for(reader.readexactly(remaining), timeout=15)
            if broadcast_flag >> 4 != 9:
                raise NarwalMqttError("Narwal rejected the broadcast subscriptions")

        responses: list[bytes] = []
        for packet_id, (topic_suffix, command_body, response_required) in enumerate(
            requests, start=1
        ):
            topic = f"/{product_id}/{device_id}/{topic_suffix}"
            if topic_suffix == "common/notify_app_event":
                response_topic = (
                    f"/{product_id}/{device_id}/general/service/response"
                )
            else:
                response_topic = (
                    f"{topic}/response" if response_required else ""
                )
            alternate_response_topic = (
                f"/{product_id}/{device_id}/{alternate_response_topic_suffix}"
                if alternate_response_topic_suffix
                else None
            )
            check_start = guard_starts and response_required and topic_suffix == "clean/start_clean"
            strict_ultra = ultra and response_required and (
                topic_suffix == "map/get_map" or ultra_check is not None
            )
            correlation = request_id = None
            if strict_ultra:
                publish_body, correlation = _ultra_publish(topic, response_topic, client_uuid, command_body)
            else:
                request_id = str(uuid.uuid4()) if check_start else None
                command_payload = _task_payload(
                    client_uuid, response_topic, command_body, request_id=request_id
                )
                publish_body = _field(topic) + b"\x00" + command_payload
            publish_packet = (
                b"\x30" + _varint(len(publish_body)) + publish_body
            )

            # The official app subscribes to each response topic before
            # publishing. Keeping activation and map/plan requests on this
            # same connection is required by older Freo cloud firmware.
            if response_required:
                subscribe_body = (
                    packet_id.to_bytes(2, "big")
                    + b"\x00"
                    + _field(response_topic)
                    + b"\x00"
                )
                subscribe_packet = (
                    b"\x82" + _varint(len(subscribe_body)) + subscribe_body
                )
                stage = f"{topic_suffix} SUBSCRIBE write"
                writer.write(subscribe_packet)
                await asyncio.wait_for(writer.drain(), timeout=15)
                stage = f"{topic_suffix} SUBACK header"
                if check_start or strict_ultra:
                    await _await_start_suback(reader, packet_id)
                else:
                    while True:
                        flag = (await asyncio.wait_for(reader.readexactly(1), timeout=15))[0]
                        remaining = await asyncio.wait_for(_read_varint(reader), timeout=15)
                        stage = f"{topic_suffix} SUBACK body"
                        await asyncio.wait_for(reader.readexactly(remaining), timeout=15)
                        if flag >> 4 == 9:
                            break

            stage = f"{topic_suffix} publish"
            # Only the final request is the command; any wake messages precede it.
            # Keep validation and the write synchronous so the map cannot change between them.
            if pre_publish_guard is not None and packet_id == len(requests):
                pre_publish_guard()
            writer.write(publish_packet)
            if guarded_start and topic_suffix in ("clean/start_clean", "clean/easy_clean/start"):
                start_written = True
                stage = "start publish drain"
            await asyncio.wait_for(writer.drain(), timeout=15)
            if not response_required:
                responses.append(b"")
                continue
            # The activation response is asynchronous in the official app.
            # Its subscription must remain active, but waiting here can
            # deadlock older Freo firmware before the map request is sent.
            if not strict_ultra and topic_suffix in {
                "common/active_robot_publish",
                "common/notify_app_event",
                "status/get_device_base_status",
            }:
                responses.append(b"")
                if topic_suffix == "common/active_robot_publish":
                    # Captures show roughly 0.6-0.8 s before the app sends its
                    # wake/read burst. The activation response itself remains
                    # asynchronous and may arrive between later SUBACKs.
                    await asyncio.sleep(1)
                continue
            if check_start:
                _LOGGER.debug("Narwal start sent; waiting for response")
            # Unrelated activity must not keep a start alive indefinitely.
            async with asyncio.timeout(15 if check_start or strict_ultra else None):
                while True:
                    if check_start or strict_ultra:
                        # Give the deadline a chance even with back-to-back buffered packets.
                        await asyncio.sleep(0)
                    stage = f"{topic_suffix} response header"
                    flag = (
                        await asyncio.wait_for(
                            reader.readexactly(1), timeout=15
                        )
                    )[0]
                    packet_type = flag >> 4
                    remaining = await asyncio.wait_for(
                        _read_varint(reader), timeout=15
                    )
                    stage = f"{topic_suffix} response body"
                    response_packet = await asyncio.wait_for(
                        reader.readexactly(remaining), timeout=15
                    )
                    actual_topic = (
                        _mqtt_publish_topic(response_packet)
                        if packet_type == 3
                        else ""
                    )
                    if response_metadata is not None and actual_topic:
                        prefix = f"/{product_id}/{device_id}/"
                        observed_topic = (
                            actual_topic[len(prefix):]
                            if actual_topic.startswith(prefix)
                            else "other"
                        )
                        observed = response_metadata.setdefault("observed_topics", [])
                        if observed_topic not in observed and len(observed) < 10:
                            observed.append(observed_topic)
                    if packet_type == 3 and _is_expected_response_topic(
                            actual_topic,
                            response_topic,
                            alternate_response_topic,
                        ):
                        if correlation is not None:
                            if (flag != 0x30 or actual_topic != response_topic
                                    or not _ultra_matches(response_packet, correlation)):
                                continue
                        elif request_id is not None:
                            if flag != 0x30 or actual_topic != response_topic:
                                continue  # never a retained or non-QoS-0 ack
                            match = _start_correlation(response_packet, request_id)
                            # Neither a success nor a rejection without a matching
                            # ID can decide this request. Keep the original deadline.
                            if match != "matched":
                                _LOGGER.debug("Narwal start response ignored correlation=%s", match)
                                continue
                            _LOGGER.debug("Narwal start response correlation=%s", match)
                        break
            response_payload = _mqtt_publish_payload(response_packet)
            if response_metadata is not None:
                response_metadata.update(
                    {
                        "response_topic": (
                            alternate_response_topic_suffix
                            if actual_topic == alternate_response_topic
                            else f"{topic_suffix}/response"
                        ),
                        "payload_length": len(response_payload),
                    }
                )
            if ultra_check is not None and not check_start:
                ultra_check(topic_suffix, response_payload)
            responses.append(response_payload)

        if capture_topic_suffix:
            capture_topic = (
                f"/{product_id}/{device_id}/{capture_topic_suffix}"
            )
            extra_topic = (
                f"/{product_id}/{device_id}/{capture_extra_topic_suffix}"
                if capture_extra_topic_suffix
                else None
            )
            stage = f"{capture_topic_suffix} broadcast"
            while True:
                packet_type = (
                    await asyncio.wait_for(reader.readexactly(1), timeout=15)
                )[0] >> 4
                remaining = await asyncio.wait_for(
                    _read_varint(reader), timeout=15
                )
                packet = await asyncio.wait_for(
                    reader.readexactly(remaining), timeout=15
                )
                actual_topic = (
                    _mqtt_publish_topic(packet) if packet_type == 3 else ""
                )
                if (
                    extra_topic is not None
                    and actual_topic == extra_topic
                    and capture_extra_payload is not None
                ):
                    capture_extra_payload["payload"] = _mqtt_publish_payload(packet)
                if (
                    packet_type == 3
                    and actual_topic == capture_topic
                ):
                    responses.append(_mqtt_publish_payload(packet))
                    break

            if extra_topic is not None and capture_extra_payload is not None:
                deadline = asyncio.get_running_loop().time() + 2
                while "payload" not in capture_extra_payload:
                    time_left = deadline - asyncio.get_running_loop().time()
                    if time_left <= 0:
                        break
                    try:
                        packet_type = (
                            await asyncio.wait_for(
                                reader.readexactly(1), timeout=time_left
                            )
                        )[0] >> 4
                        remaining = await asyncio.wait_for(
                            _read_varint(reader), timeout=time_left
                        )
                        packet = await asyncio.wait_for(
                            reader.readexactly(remaining), timeout=time_left
                        )
                    except TimeoutError:
                        break
                    if (
                        packet_type == 3
                        and _mqtt_publish_topic(packet) == extra_topic
                    ):
                        capture_extra_payload["payload"] = _mqtt_publish_payload(
                            packet
                        )

        return tuple(responses)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, NarwalMqttError) as err:
        if start_written:
            if stage == "start publish drain":
                raise NarwalMqttError(
                    "Narwal start may have been sent; outcome unknown. Check robot status before retrying."
                ) from err
            raise NarwalMqttError(
                "Narwal start sent; no matching response; outcome unknown. Check robot status before retrying."
            ) from err
        if isinstance(err, NarwalMqttError):
            raise
        if guarded_start:
            raise NarwalMqttError(f"Narwal failed during {stage}; start not sent") from err
        raise NarwalMqttError(
            f"Unable to send the Narwal command during {stage}"
        ) from err
    finally:
        if writer is not None:
            try:
                writer.write(b"\xE0\x00")
                await asyncio.wait_for(writer.drain(), timeout=2)
            except (OSError, ConnectionError):
                pass
            finally:
                # Cancellation during DISCONNECT must still release the socket.
                writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=2)
            except (OSError, ConnectionError):
                pass


async def async_request(
    broker_url: str,
    access_token: str,
    client_uuid: str,
    product_id: str,
    device_id: str,
    topic_suffix: str,
    command_body: bytes = b"",
    *,
    activate_robot: bool = False,
    response_required: bool = True,
    alternate_response_topic_suffix: str | None = None,
    response_metadata: dict[str, Any] | None = None,
    pre_publish_guard: Callable[[], None] | None = None,
) -> bytes:
    """Send a request, optionally activating app-style robot publishing first."""
    if activate_robot:
        responses = await _async_request_sequence(
            broker_url,
            access_token,
            client_uuid,
            product_id,
            device_id,
            _wake_requests()
            + ((topic_suffix, command_body, response_required),),
            alternate_response_topic_suffix=alternate_response_topic_suffix,
            response_metadata=response_metadata,
            pre_publish_guard=pre_publish_guard,
        )
        return responses[-1]
    return await _async_request_once(
        broker_url,
        access_token,
        client_uuid,
        product_id,
        device_id,
        topic_suffix,
        command_body,
        response_required=response_required,
        alternate_response_topic_suffix=alternate_response_topic_suffix,
        response_metadata=response_metadata,
        pre_publish_guard=pre_publish_guard,
    )


async def async_request_base_status(
    broker_url: str,
    access_token: str,
    client_uuid: str,
    product_id: str,
    device_id: str,
    *,
    capture_display: bool = False,
) -> tuple[bytes, bytes | None]:
    """Capture base status and, while cleaning, the latest display map."""
    captured: dict[str, bytes] = {}
    responses = await _async_request_sequence(
        broker_url,
        access_token,
        client_uuid,
        product_id,
        device_id,
        _wake_requests(),
        capture_topic_suffix="status/robot_base_status",
        capture_extra_topic_suffix="map/display_map" if capture_display else None,
        capture_extra_payload=captured,
    )
    return responses[-1], captured.get("payload")


async def async_publish_task_command(
    broker_url: str,
    access_token: str,
    client_uuid: str,
    product_id: str,
    device_id: str,
    action: str,
    room_ids: list[int] | None = None,
    *,
    map_id: int = 0,
    mode: int = 1,
    suction: int = 2,
    humidity: int = 2,
    cycles: int = 1,
    room_templates: dict[int, bytes] | None = None,
    response_required: bool = True,
    pre_publish_guard: Callable[[], None] | None = None,
    expected_map: NarwalMap | None = None,
) -> None:
    """Publish one captured task command using a short-lived MQTT session."""
    if action not in {
        "pause",
        "resume",
        "easy_clean_start",
        "force_end",
        "recall",
        "wash_and_dry_mop",
        "finish_station",
    }:
        raise ValueError(f"Unsupported Narwal task action: {action}")

    if action == "easy_clean_start" and uses_start_clean(product_id, mode):
        topic_suffix = "clean/start_clean"
        command_body = _start_clean_body(
            room_ids or [],
            map_id=map_id,
            mode=mode,
            product_id=product_id,
            suction=suction,
            humidity=humidity,
            cycles=cycles,
        )
    elif action == "easy_clean_start":
        if product_id == Z_ULTRA_PRODUCT_ID:
            raise ValueError("Choose a manual Z Ultra mode; Freo Mind unsupported")
        topic_suffix = "clean/easy_clean/start"
        command_body = _easy_clean_body(
            room_ids or [],
            mode,
            suction,
            humidity,
            cycles,
            room_templates,
            require_room_templates=(product_id in Z10_PRODUCT_IDS and mode == 1),
        )
    elif action == "force_end":
        topic_suffix = "task/force_end"
        command_body = _force_end_body()
    elif action == "recall":
        topic_suffix = "supply/recall"
        command_body = b""
    elif action == "wash_and_dry_mop":
        topic_suffix = "supply/wash_and_dry_mop"
        command_body = b""
    elif action == "finish_station":
        topic_suffix = "task/force_end"
        command_body = b""
    else:
        topic_suffix = f"task/{action}"
        command_body = b""
    wait_for_response = response_required and action != "finish_station"
    _LOGGER.debug(
        "Narwal task route product_id=%s action=%s mode=%s map_id=%s "
        "topic=%s response_required=%s",
        product_id,
        action,
        mode,
        map_id,
        topic_suffix,
        wait_for_response,
    )
    modern_start = action == "easy_clean_start" and uses_start_clean(product_id, mode)
    with start_guard(product_id, device_id, mode if action == "easy_clean_start" else 0):
        if modern_start and product_id == Z_ULTRA_PRODUCT_ID:
            if (not wait_for_response or expected_map is None or expected_map.revision != map_id
                    or pre_publish_guard is None):
                raise NarwalMqttError("Z Ultra requires a guarded map and acknowledgement; start not sent")
            selected = tuple(room_ids or ())

            def check_reply(topic: str, data: bytes) -> None:
                if topic == "map/get_map":
                    verify_ultra_map(data, expected_map, selected)
                else:
                    verify_ultra_status(data, map_id, mode)

            replies = await _async_request_sequence(
                broker_url, access_token, client_uuid, product_id, device_id,
                (("map/get_map", b"", True), ("status/get_device_base_status", b"", True),
                 (topic_suffix, command_body, True)),
                ultra_check=check_reply, pre_publish_guard=pre_publish_guard,
            )
            response = replies[-1]
        else:
            response = await async_request(
                broker_url,
                access_token,
                client_uuid,
                product_id,
                device_id,
                topic_suffix,
                command_body,
                response_required=wait_for_response,
                **({"pre_publish_guard": pre_publish_guard} if pre_publish_guard is not None else {}),
            )
    if modern_start and wait_for_response:
        _validate_command_response(response)
        outcome = "accepted"
    else:
        outcome = "response received" if wait_for_response else "sent without acknowledgement"
    _LOGGER.debug(
        "Narwal task %s product_id=%s action=%s topic=%s",
        outcome,
        product_id,
        action,
        topic_suffix,
    )
