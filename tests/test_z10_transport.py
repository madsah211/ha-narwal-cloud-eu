"""Offline wire tests; inject MQTT 5 packets at the asyncio connection boundary."""

import asyncio
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_auth import API

mqtt = sys.modules["narwal_cloud.mqtt"]
proto = sys.modules["narwal_cloud.protocol"]
PRODUCT = "tPQJmoIbEC"
OTHER = "OlkUn3oUCu"
REQUEST = "12345678-0000-4000-8000-000000000001"
STALE = "12345678-0000-4000-8000-000000000002"
TOPIC = f"/{PRODUCT}/private-device/clean/start_clean/response"
OK = b"\x00\x01\x00\x00"
BROADCAST = b"\xff\xfe\x00" + bytes(8)


def packet(flag, body):
    return bytes([flag]) + mqtt._varint(len(body)) + body


def reply(request=None, result=1, *, topic=TOPIC, flag=0x30, props=b"", header=b""):
    if request is not None:
        info = mqtt._protobuf_string(1, topic) + mqtt._protobuf_string(2, request)
        header += mqtt._protobuf_message(5, info)
    payload = b"\x01" + mqtt._varint(len(header)) + header + bytes([8, result])
    return packet(flag, mqtt._field(topic) + mqtt._varint(len(props)) + props + payload)


class Transport(unittest.IsolatedAsyncioTestCase):
    async def exchange(self, *, suback=OK, broadcast=BROADCAST, replies=None,
                       product=PRODUCT, mode=2, action="easy_clean_start",
                       early=b"", before=b"", flag=0x90, expected_sends=1, error=None, eof=True):
        reader = asyncio.StreamReader()
        reader.feed_data(b"\x20\x03\x00\x00\x00" + early + packet(0x90, broadcast))
        reader.feed_data(before)
        if suback is not None:
            reader.feed_data(packet(flag, suback))
        reader.feed_data(reply(REQUEST) if replies is None else replies)
        if eof:
            reader.feed_eof()
        writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
        client = API.NarwalCloudClient(object(), "private-token", "refresh", "private-client")
        client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
        failure = None
        with (
            patch.object(asyncio, "open_connection", AsyncMock(return_value=(reader, writer))) as connect,
            patch.object(mqtt.uuid, "uuid4", side_effect=["session", REQUEST]),
            patch.object(mqtt.ssl, "create_default_context", return_value=object()),
            self.assertLogs(mqtt._LOGGER, level="DEBUG") as log,
        ):
            try:
                await client.async_send_task_command(
                    "private-device", product, action, [4], map_id=42, mode=mode,
                    room_templates={4: b"\x08\x04"},
                )
            except API.NarwalCloudError as exc:
                failure = str(exc)
        connect.assert_awaited_once()
        writer.close.assert_called_once()
        writer.wait_closed.assert_awaited_once()
        frames = [c.args[0] for c in writer.write.call_args_list]
        self.assertEqual(frames[-1], b"\xe0\x00")
        sends = [p for p in frames if p[0] == 0x30]
        self.assertEqual(len(sends), expected_sends)
        self.logs = " ".join(log.output)
        for private in (REQUEST, STALE, "private-device", "private-token", "private-client"):
            self.assertNotIn(private, self.logs + str(failure))
        if error is not None:
            self.assertIsNotNone(failure, "Unexpected command success")
            self.assertRegex(failure, error)
        else:
            self.assertIsNone(failure)
        return sends

    async def test_invalid_publish_properties_never_confirm_start(self):
        content = b"\x03" + mqtt._field("a")
        topic = b"\x08" + mqtt._field("a/b")
        expiry = bytes.fromhex("0200000001")
        user = b"\x26" + mqtt._field("key") + mqtt._field("value")
        for malformed in (
            bytes.fromhex("230000"), bytes.fromhex("230001"), content * 2,
            topic * 2, expiry * 2, bytes.fromhex("01000100"), b"\x01\x02",
            b"\x03\x00\x01\xff", b"\x03\x00\x01\x00", b"\x08\x00\x00",
            b"\x08" + mqtt._field("a/#"), user[:-1], b"\x0b\x00", b"\x02\x01",
        ):
            with self.subTest(properties=malformed):
                bad = reply(REQUEST, props=malformed)
                await self.exchange(replies=bad + reply(REQUEST, 2), error="result code 2")
                self.assertIn("correlation=malformed", self.logs)
                self.assertNotIn("accepted", self.logs)
                await self.exchange(replies=bad, error="outcome unknown")
        valid = content + topic + expiry + user * 2 + bytes.fromhex("01000b010b02")
        await self.exchange(replies=reply(REQUEST, props=valid))

    async def test_stalled_setup_writes_release_start(self):
        # Shorten the actual transport limits. A separate watchdog catches
        # a missing timeout without making the test hang indefinitely.
        for mode, step in ((2, 1), (2, 2), (2, 3), (1, 1), (1, 2), (1, 3)):
            with self.subTest(mode=mode, write=step):
                reader = asyncio.StreamReader()
                reader.feed_data(bytes.fromhex("2003000000") + packet(0x90, BROADCAST)
                                 + packet(0x90, OK))
                frames = []
                blocked = asyncio.Event()

                async def drain():
                    if len(frames) >= step:
                        blocked.set()
                        await asyncio.Event().wait()

                writer = Mock(write=frames.append, drain=drain, wait_closed=AsyncMock())
                client = API.NarwalCloudClient(object(), "token", "refresh", "client")
                client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
                wait_for = asyncio.wait_for

                async def short(aw, timeout):
                    return await wait_for(aw, min(0.06, timeout))

                with (
                    patch.object(asyncio, "open_connection", AsyncMock(return_value=(reader, writer))),
                    patch.object(mqtt.ssl, "create_default_context", return_value=object()),
                    patch.object(asyncio, "wait_for", short),
                ):
                    start = asyncio.create_task(client.async_send_task_command(
                        "private-device", PRODUCT, "easy_clean_start", [4], map_id=42,
                        mode=mode, room_templates={4: b"\x08\x04"},
                    ))
                    try:
                        await wait_for(blocked.wait(), 1)
                        self.assertIn((PRODUCT, "private-device"), mqtt._PENDING_STARTS)
                        expected = "outcome unknown" if mode == 1 and step == 3 else "start not sent"
                        with self.assertRaisesRegex(API.NarwalCloudError, expected):
                            await wait_for(asyncio.shield(start), 0.6)
                    finally:
                        if not start.done():
                            # Unblock the old, unlimited disconnect path on regression.
                            writer.drain = AsyncMock()
                            writer.wait_closed = AsyncMock()
                            start.cancel()
                        await asyncio.gather(start, return_exceptions=True)
                self.assertEqual(sum(f[0] == 0x30 for f in frames), int(mode == 1 and step == 3))
                writer.close.assert_called_once()
                self.assertNotIn((PRODUCT, "private-device"), mqtt._PENDING_STARTS)
                await self.exchange()

    async def test_subscription_denied(self):
        await self.exchange(suback=b"\x00\x01\x00\x80", expected_sends=0, error="SUBACK")

    async def test_broadcast_is_not_the_command_subscription(self):
        for invalid in (OK, BROADCAST[:-1], b"\x00\x01" + BROADCAST[2:]):
            with self.subTest(invalid=invalid):
                await self.exchange(broadcast=invalid, expected_sends=0, error="SUBACK")
        await self.exchange(suback=b"\xff\xfe\x00\x00", expected_sends=0, error="SUBACK")

    async def test_invalid_suback(self):
        for body in (b"", b"\x00\x02\x00\x00", b"\x00\x01\x00", OK + b"\x00",
                     b"\x00\x01\x00\x87", b"\x00\x01\x00\x03", b"\x00\x01\x80",
                     b"\x00\x01\x05\x00", b"\x00\x01\x80\x00\x00"):
            with self.subTest(body=body):
                await self.exchange(suback=body, expected_sends=0, error="SUBACK")
        await self.exchange(flag=0x91, expected_sends=0, error="SUBACK")

    async def test_suback_properties_and_interleaving(self):
        reason = b"\x1f\x00\x80" + b"x" * 128
        await self.exchange(suback=b"\x00\x01\x83\x01" + reason + b"\x00",
                            broadcast=BROADCAST[:-1] + b"\x87", before=reply(STALE))
        await self.exchange(suback=b"\x00\x01\x83\x01" + reason + b"\x80",
                            expected_sends=0, error="SUBACK")

    async def test_stale_success(self):
        await self.exchange(replies=reply(STALE), error="response")

    async def test_mismatch_then_current(self):
        await self.exchange(replies=reply(STALE) + reply(REQUEST, 2), error="result code 2")
        await self.exchange(replies=reply(STALE, 2) + reply(REQUEST))

    async def test_topic_and_result(self):
        await self.exchange(replies=reply(topic=TOPIC + "/other") + reply(REQUEST, 2),
                            error="result code 2")
        await self.exchange(replies=b"", error="response")
        await self.exchange(replies=reply(REQUEST))
        await self.exchange(replies=reply(), error="outcome unknown")

    async def test_stale_then_unidentified_cannot_downgrade(self):
        await self.exchange(replies=reply(STALE) + reply(), error="response")

    async def test_no_echo_is_reported_as_unverified(self):
        await self.exchange(replies=reply(header=b"\x08\x01"), error="outcome unknown")
        self.assertIn("correlation=absent", self.logs)
        self.assertNotIn("accepted", self.logs)
        self.assertNotIn("completed", self.logs)
        await self.exchange(replies=reply(result=2), error="outcome unknown")
        self.assertNotIn("accepted", self.logs)

    async def test_wrong_mqtt_correlation_and_retained_reply(self):
        prop = b"\x09" + mqtt._field(STALE)
        user = b"\x26" + mqtt._field("key") + mqtt._field("x" * 130)
        for stale in (reply(REQUEST, props=user + prop), reply(REQUEST, flag=0x31)):
            with self.subTest(stale=stale):
                await self.exchange(replies=stale + reply(REQUEST, 2), error="result code 2")
        await self.exchange(replies=reply(REQUEST, props=user))

    async def test_bad_echo_does_not_count_as_missing(self):
        for invalid in (b"\x2a\x06", b"\x28\x01", b"\x2a\x02\x12\x00",
                        b"\x2a\x02\x10\x01", b"\x2a\x02\x12\x04",
                        b"\x2a\x00\x2a\x00", b"\x2a\x06\x12\x01a\x12\x01b"):
            with self.subTest(invalid=invalid):
                await self.exchange(replies=reply(header=invalid), error="response")

    async def test_start_wire_and_routing(self):
        for product in (PRODUCT, OTHER):
            for mode in range(2, 6):
                topic = TOPIC.replace(PRODUCT, product)
                frames = await self.exchange(product=product, mode=mode,
                    replies=reply(REQUEST, topic=topic, header=b"\x0a\x80\x01" + b"z" * 128))
                _, pos = proto.read_varint(frames[0], 1)
                prefix = mqtt._field(topic.removesuffix("/response")) + b"\x00"
                self.assertTrue(frames[0][pos:].startswith(prefix))
                hdr, body = proto.unwrap_transport(frames[0][pos + len(prefix):])
                fields = proto.decode_fields(hdr)
                meta, = [f for f in fields if f.number == 5]
                self.assertEqual([(f.number, f.value) for f in proto.decode_fields(meta.value)],
                                 [(1, topic.encode()), (2, REQUEST.encode())])
                self.assertEqual(body, mqtt._start_clean_body([4], map_id=42, mode=mode,
                                 product_id=product, suction=2, humidity=2, cycles=1))
                self.assertIn("correlation=matched", self.logs)
                await self.exchange(product=product, mode=mode, replies=reply(STALE, topic=topic),
                                    error="response")
                await self.exchange(product=product, mode=mode, suback=b"\x00\x01\x00\x87",
                                    expected_sends=0, error="SUBACK")

    async def test_real_deadlines_without_eof_or_retry(self):
        # Shorten real deadlines, not the socket operations.
        original = asyncio.timeout
        with patch.object(asyncio, "timeout", side_effect=lambda delay: original(0.15)):
            await self.exchange(suback=None, replies=b"", eof=False,
                                expected_sends=0, error="SUBACK.*not sent")
            await self.exchange(replies=reply(STALE), eof=False, error="start sent.*response.*outcome unknown")
            self.assertIn("mismatch", self.logs)
            self.assertNotIn("accepted", self.logs)

    async def test_unidentified_never_decides_before_identified(self):
        await self.exchange(replies=reply() + reply(REQUEST, 2), error="result code 2")
        self.assertNotIn("accepted", self.logs)
        await self.exchange(replies=reply(result=2) + reply(REQUEST))
        self.assertIn("correlation=matched", self.logs)

    async def test_first_subscription_interleaving(self):
        status = reply(topic=f"/{PRODUCT}/private-device/status/robot_base_status")
        await self.exchange(early=status + status, before=status)
        await self.exchange(early=status, broadcast=OK, error="SUBACK", expected_sends=0)
        await self.exchange(early=packet(0xE0, b""), error="SUBACK", expected_sends=0)

    async def test_concurrent_starts_are_not_queued(self):
        client = API.NarwalCloudClient(object(), "token", "refresh", "client")
        client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def hold(*args, **kwargs):
            calls.append(args[4])
            if len(calls) == 1:
                entered.set()
                await release.wait()
            return bytes.fromhex("01000801")

        async def start(device, mode):
            await client.async_send_task_command(device, PRODUCT, "easy_clean_start", [4],
                                                map_id=42, mode=mode)

        with patch.object(mqtt, "async_request", hold):
            first = asyncio.create_task(start("robot-a", 2))
            try:
                await asyncio.wait_for(entered.wait(), 2)
                with self.assertRaisesRegex(API.NarwalCloudError, "already.*not sent"):
                    await asyncio.wait_for(start("robot-a", 3), 1)
                await asyncio.wait_for(start("robot-b", 2), 1)
                self.assertEqual(calls, ["robot-a", "robot-b"])
            finally:
                first.cancel()
                release.set()
                await asyncio.gather(first, return_exceptions=True)
            await start("robot-a", 3)
            self.assertEqual(calls, ["robot-a", "robot-b", "robot-a"])

    async def test_only_one_publish_until_timeout_or_matching_response(self):
        reader = asyncio.StreamReader()
        reader.feed_data(bytes.fromhex("2003000000") + packet(0x90, BROADCAST) + packet(0x90, OK))
        published = asyncio.Event()
        frames = []

        def record(frame):
            if frame[0] == 0x30:
                frames.append(frame)
                published.set()

        writer = Mock(write=record, drain=AsyncMock(), wait_closed=AsyncMock())
        client = API.NarwalCloudClient(object(), "token", "refresh", "client")
        client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")

        async def start(mode):
            await client.async_send_task_command("private-device", PRODUCT, "easy_clean_start",
                                                [4], map_id=42, mode=mode)

        with (
            patch.object(asyncio, "open_connection", AsyncMock(return_value=(reader, writer))) as connect,
            patch.object(mqtt.ssl, "create_default_context", return_value=object()),
        ):
            first = asyncio.create_task(start(2))
            try:
                await asyncio.wait_for(published.wait(), 2)
                with self.assertRaisesRegex(API.NarwalCloudError, "already.*not sent"):
                    await asyncio.wait_for(start(3), 1)
                _, pos = proto.read_varint(frames[0], 1)
                header, _ = proto.unwrap_transport(mqtt._mqtt_publish_payload(frames[0][pos:]))
                info, = [f.value for f in proto.decode_fields(header) if f.number == 5]
                ident, = [f.value for f in proto.decode_fields(info) if f.number == 2]
                reader.feed_data(reply() + reply(ident.decode("ascii"), 2))
                with self.assertRaisesRegex(API.NarwalCloudError, "result code 2"):
                    await asyncio.wait_for(first, 2)
                connect.assert_awaited_once()
                self.assertEqual(len(frames), 1)
            finally:
                first.cancel()
                await asyncio.gather(first, return_exceptions=True)
        await self.exchange(mode=3)

    async def test_guard_before_discovery(self):
        for product in (PRODUCT, OTHER):
            with self.subTest(product=product):
                entered, release = asyncio.Event(), asyncio.Event()
                client = API.NarwalCloudClient(object(), "token", "refresh", "client")
                peer = API.NarwalCloudClient(object(), "token", "refresh", "peer")
                url = "mqtts://example.invalid:8883"

                async def discover():
                    entered.set()
                    await release.wait()
                    return url

                client.async_get_broker_url = discover
                peer.async_get_broker_url = AsyncMock(return_value=url)

                async def start(c):
                    await c.async_send_task_command("robot", product, "easy_clean_start",
                                                    [4], map_id=42, mode=2)

                with patch.object(mqtt, "async_request", AsyncMock(return_value=bytes.fromhex("01000801"))) as send:
                    first = asyncio.create_task(start(client))
                    try:
                        await asyncio.wait_for(entered.wait(), 2)
                        with self.assertRaisesRegex(API.NarwalCloudError, "already.*not sent"):
                            await asyncio.wait_for(start(peer), 1)
                        peer.async_get_broker_url.assert_not_awaited()
                        send.assert_not_awaited()
                    finally:
                        release.set()
                        await first
                    send.assert_awaited_once()
                    await start(peer)
                    self.assertEqual(send.await_count, 2)

    async def test_cancel_during_discovery_releases_guard(self):
        client = API.NarwalCloudClient(object(), "token", "refresh", "client")
        entered = asyncio.Event()

        async def blocked():
            entered.set()
            await asyncio.Event().wait()

        client.async_get_broker_url = blocked
        with patch.object(mqtt, "async_request", AsyncMock()) as send:
            first = asyncio.create_task(client.async_send_task_command(
                "private-device", PRODUCT, "easy_clean_start", [4], map_id=42, mode=2))
            await asyncio.wait_for(entered.wait(), 2)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            send.assert_not_awaited()
        await self.exchange()

    def test_unsigned_encoder_fails_fast(self):
        # Bound allocations even if the negative-value check regresses.
        with patch.object(mqtt, "bytearray", side_effect=AssertionError("allocated"), create=True):
            with self.assertRaises(ValueError):
                mqtt._varint(-1)
        self.assertEqual(mqtt._varint(0), b"\x00")
        self.assertEqual(mqtt._varint(128), b"\x80\x01")
        with self.assertRaisesRegex(ValueError, "room ID"):
            mqtt._start_clean_body([-1], map_id=42, mode=3, product_id=OTHER)

    async def test_invalid_rooms_never_reach_encoder_or_broker(self):
        client = API.NarwalCloudClient(object(), "token", "refresh", "client")
        client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
        with patch.object(mqtt, "_protobuf_varint", side_effect=AssertionError("encoded invalid room")), \
             patch.object(mqtt, "async_request", AsyncMock()) as send:
            for invalid in (-1, 0, True, 2.5, "4"):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(API.NarwalCloudError, "room ID"):
                    await client.async_send_task_command("private-device", PRODUCT, "easy_clean_start",
                                                        [4, invalid], map_id=42, mode=2)
            send.assert_not_awaited()
            client.async_get_broker_url.assert_not_awaited()

    async def test_broken_reply_cannot_mask_current_result(self):
        broken_header = reply(header=b"\x2a\x01\x80")
        broken_body = reply(REQUEST)[:-2] + b"\x10\x01"
        for broken in (broken_header, broken_body):
            with self.subTest(header=broken == broken_header):
                await self.exchange(replies=broken + reply(REQUEST, 2), error="result code 2")
                await self.exchange(replies=broken + reply(REQUEST))
                await self.exchange(replies=broken, error="start sent.*outcome unknown")

    async def test_bad_frame_length_after_publish_is_not_safe_to_retry(self):
        await self.exchange(replies=b"\x30\x80\x80\x80\x80", error="start sent.*outcome unknown")

    async def test_publish_timeout_and_disconnect_cancellation(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                reader = asyncio.StreamReader()
                reader.feed_data(bytes.fromhex("2003000000") + packet(0x90, BROADCAST)
                                 + packet(0x90, OK) + reply(REQUEST))
                writer = Mock(wait_closed=AsyncMock())
                closing = asyncio.Event()

                async def drain():
                    frame = writer.write.call_args.args[0]
                    if not cancel and frame[0] == 0x30:
                        raise TimeoutError
                    if cancel and frame[0] == 0xE0:
                        closing.set()
                        await asyncio.Event().wait()

                writer.drain = drain
                client = API.NarwalCloudClient(object(), "token", "refresh", "client")
                client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
                with (
                    patch.object(asyncio, "open_connection", AsyncMock(return_value=(reader, writer))),
                    patch.object(mqtt.ssl, "create_default_context", return_value=object()),
                    patch.object(mqtt.uuid, "uuid4", side_effect=["session", REQUEST]),
                ):
                    task = asyncio.create_task(client.async_send_task_command(
                        "private-device", PRODUCT, "easy_clean_start", [4], map_id=42, mode=2))
                    if cancel:
                        await asyncio.wait_for(closing.wait(), 2)
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                    else:
                        with self.assertRaisesRegex(API.NarwalCloudError, "may have been sent.*outcome unknown"):
                            await task
                writer.close.assert_called_once()
                self.assertEqual(sum(call.args[0][0] == 0x30 for call in writer.write.call_args_list), 1)
                await self.exchange()

    async def test_combined_modes_match_beta4_wire(self):
        # Fixed v0.11.0-beta.4 bodies, not generated by the current builder.
        for mode, expected in (
            (4, "0a1c082a12140a0408011004120a0804100218012002380118011a002804"),
            (5, "0a1e082a12160a0408011004120c08051002180120022801300118011a002805"),
        ):
            frame, = await self.exchange(mode=mode)
            _, pos = proto.read_varint(frame, 1)
            _, body = proto.unwrap_transport(mqtt._mqtt_publish_payload(frame[pos:]))
            self.assertEqual(body.hex(), expected)

    async def test_traffic_cannot_extend_deadline(self):
        # A long run of already buffered unrelated packets must yield to the timer.
        status = reply(topic=f"/{PRODUCT}/private-device/status/robot_base_status")
        original = asyncio.timeout
        with patch.object(asyncio, "timeout", side_effect=lambda delay: original(0.05)):
            traffic = status * 30000
            await self.exchange(early=traffic, expected_sends=0, error="SUBACK.*not sent")
            await self.exchange(before=traffic, expected_sends=0, error="SUBACK.*not sent")
            await self.exchange(replies=traffic + reply(REQUEST), error="response.*outcome unknown")

    async def test_legacy_bytes_through_api(self):
        frame, = await self.exchange(product="YJCC012", mode=4, suback=None, replies=b"")
        _, pos = proto.read_varint(frame, 1)
        prefix = mqtt._field("/YJCC012/private-device/clean/easy_clean/start") + b"\x00"
        self.assertTrue(frame[pos:].startswith(prefix))
        _, body = proto.unwrap_transport(frame[pos + len(prefix):])
        self.assertEqual(body.hex(), "080410011a0e0804100132080802100118022001")
        self.assertIn("sent without acknowledgement", self.logs)
        self.assertNotIn("accepted", self.logs)

    async def test_legacy_no_wait(self):
        for product, mode in (("YJCC012", 2), (PRODUCT, 1), (OTHER, 1), ("unknown", 3)):
            frames = await self.exchange(product=product, mode=mode, replies=b"", suback=None)
            self.assertIn(b"/clean/easy_clean/start", frames[0])
        frames = await self.exchange(action="recall", replies=b"", suback=None)
        self.assertIn(b"/supply/recall", frames[0])


class StartEntryPoints(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def vacuum(product, mode):
        # Import the real entity with only the HA platform types stubbed.
        from types import SimpleNamespace as NS
        from test_coordinator import COORDINATOR

        platform = sys.modules["homeassistant.helpers.update_coordinator"]
        modules = {
            "homeassistant.components": NS(),
            "homeassistant.components.vacuum": NS(
                StateVacuumEntity=type("Vac", (), {}), VacuumActivity=object,
                VacuumEntityFeature=NS(STATE=1, PAUSE=2, START=4, STOP=8,
                                       RETURN_HOME=16, FAN_SPEED=32, CLEAN_AREA=64),
                Segment=object,
            ),
            "homeassistant.config_entries": NS(ConfigEntry=object),
            "homeassistant.helpers.device_registry": NS(DeviceInfo=dict),
            "homeassistant.helpers.entity_platform": NS(AddEntitiesCallback=object),
            "narwal_cloud.select": NS(CYCLE_OPTIONS={}, HUMIDITY_OPTIONS={},
                                      MODE_OPTIONS={}, SUCTION_OPTIONS={}),
        }
        with patch.dict(sys.modules, modules), patch.object(
            platform, "CoordinatorEntity", platform.DataUpdateCoordinator, create=True
        ):
            from narwal_cloud.vacuum import NarwalCloudVacuum

        class Coordinator(NS):
            async_require_room_templates = COORDINATOR.NarwalCloudCoordinator.async_require_room_templates
            room_templates_for_mode = COORDINATOR.NarwalCloudCoordinator.room_templates_for_mode

        client = API.NarwalCloudClient(object(), "token", "refresh", "client")
        client.async_get_broker_url = AsyncMock(return_value="mqtts://example.invalid:8883")
        entity = object.__new__(NarwalCloudVacuum)
        entity.coordinator = Coordinator(
            client=client, device_id="robot", product_id=product, cleaning_mode=mode,
            clean_plans=[], data={"status": {"free": True}}, suction_power=2,
            mop_humidity=2, cleaning_cycles=1, async_request_refresh=AsyncMock(),
            map_data=NS(revision=42, rooms=[NS(room_id=1, name="Kitchen", room_type=4, instance_index=1)]),
        )
        return entity

    async def test_mode_change_during_template_refresh(self):
        from types import SimpleNamespace as NS

        for product in (PRODUCT, OTHER):
            entity = self.vacuum(product, 1)
            c = entity.coordinator
            entered, release = asyncio.Event(), asyncio.Event()

            async def refresh():
                entered.set()
                await release.wait()
                c.clean_plans = [NS(mode=1, room_templates={1: b"\x08\x01"})]

            c.async_refresh_rooms = refresh
            with patch.object(mqtt, "async_request", AsyncMock(return_value=bytes.fromhex("01000801"))) as send:
                first = asyncio.create_task(entity.async_start())
                try:
                    await asyncio.wait_for(entered.wait(), 1)
                    c.cleaning_mode = 2
                    for second in (entity.async_start, lambda: entity.async_clean_segments(["1"])):
                        with self.assertRaisesRegex(API.NarwalCloudError, "already.*not sent"):
                            await asyncio.wait_for(second(), 1)
                    c.client.async_get_broker_url.assert_not_awaited()
                finally:
                    release.set()
                    await asyncio.wait_for(first, 1)
                send.assert_awaited_once()
                self.assertEqual(send.await_args.args[5], "clean/easy_clean/start")
                self.assertFalse(send.await_args.kwargs["response_required"])
                await entity.async_start()
                self.assertEqual(send.await_args.args[5], "clean/start_clean")

    async def test_mode_one_and_manual_share_reservation(self):
        for product in (PRODUCT, OTHER):
            for initial, other in ((1, 1), (2, 1), (1, 2)):
                with self.subTest(initial=initial, other=other, product=product):
                    c = self.vacuum(product, initial).coordinator
                    entered = asyncio.Event()

                    async def blocked():
                        entered.set()
                        await asyncio.Event().wait()

                    async def start(mode):
                        await c.client.async_send_task_command(
                            c.device_id, product, "easy_clean_start", [1], map_id=42,
                            mode=mode, room_templates={1: b"\x08\x01"},
                        )

                    c.client.async_get_broker_url = AsyncMock(side_effect=blocked)
                    first = asyncio.create_task(start(initial))
                    try:
                        await asyncio.wait_for(entered.wait(), 1)
                        with self.assertRaisesRegex(API.NarwalCloudError, "already.*not sent"):
                            await asyncio.wait_for(start(other), 0.3)
                        c.client.async_get_broker_url.assert_awaited_once()
                    finally:
                        first.cancel()
                        await asyncio.gather(first, return_exceptions=True)
                    self.assertNotIn((product, c.device_id), mqtt._PENDING_STARTS)

    async def test_z10_segments_all_or_none(self):
        from types import SimpleNamespace as NS

        for product in (PRODUCT, OTHER):
            for mode in (1, 2):
                v = self.vacuum(product, mode)
                c = v.coordinator
                c.map_data.rooms.append(proto.NarwalRoom(2, "Study", 5, 1))
                c.clean_plans = [NS(mode=1, room_templates={1: b"\x08\x01", 2: b"\x08\x02"})]
                with patch.object(mqtt, "async_request", AsyncMock(return_value=bytes.fromhex("01000801"))) as send:
                    for bad in ("999", "oops", "1", "0", "-1", True, 2.5, None, "2_0", str(2**64)):
                        with self.subTest(bad=bad, mode=mode, product=product):
                            with self.assertRaisesRegex(API.NarwalCloudError, "room"):
                                await v.async_clean_segments(["1", bad])
                    send.assert_not_awaited()
                    c.client.async_get_broker_url.assert_not_awaited()
                    await v.async_clean_segments(["2", "1"])
                    send.assert_awaited_once()
                    if mode == 2:
                        self.assertEqual(send.await_args.args[6], mqtt._start_clean_body(
                            [2, 1], map_id=42, mode=2, product_id=product))

    async def test_duplicate_and_oversized_ids_before_discovery(self):
        for product in (PRODUCT, OTHER):
            for mode in (1, 2):
                c = self.vacuum(product, mode).coordinator
                with patch.object(mqtt, "async_request", AsyncMock()) as send:
                    for bad in (1, 2**64):
                        with self.subTest(mode=mode, bad=bad, product=product):
                            with self.assertRaisesRegex(API.NarwalCloudError, "room ID"):
                                await c.client.async_send_task_command(
                                    c.device_id, product, "easy_clean_start", [1, bad],
                                    map_id=42, mode=mode, room_templates={1: b"x", bad: b"y"},
                                )
                    c.client.async_get_broker_url.assert_not_awaited()
                    send.assert_not_awaited()
        mqtt.validate_start_rooms([1, 2**64 - 1])

    async def test_map_change_during_template_refresh(self):
        from types import SimpleNamespace as NS

        for whole in (False, True):
            for change in ("revision", "rooms", "name", "room_type", "instance_index"):
                v = self.vacuum(PRODUCT, 1)
                c = v.coordinator

                async def refresh():
                    if change == "revision":
                        c.map_data.revision += 1
                    elif change == "rooms":
                        c.map_data.rooms = [proto.NarwalRoom(2, "Study", 5, 1)]
                    else:
                        setattr(c.map_data.rooms[0], change, "Dining" if change == "name" else 9)
                    c.clean_plans = [NS(mode=1, room_templates={1: b"x", 2: b"y"})]

                c.async_refresh_rooms = refresh
                with patch.object(mqtt, "async_request", AsyncMock()) as send:
                    with self.assertRaisesRegex(API.NarwalCloudError, "map changed"):
                        if whole:
                            await v.async_start()
                        else:
                            await v.async_clean_segments(["1"])
                    send.assert_not_awaited()
                    c.client.async_get_broker_url.assert_not_awaited()
                    self.assertNotIn((PRODUCT, c.device_id), mqtt._PENDING_STARTS)

    async def test_entity_map_guard_at_publish(self):
        for product in (PRODUCT, OTHER):
            for mode in range(1, 6):
                for whole in (False, True):
                    for stage, change in (
                        ("broker", "revision"), ("connect", "room_id"),
                        ("suback", "name"), ("suback", "room_type"),
                        ("suback", "instance_index"), ("suback", "unchanged"),
                    ):
                        with self.subTest(product=product, mode=mode, whole=whole,
                                          stage=stage, change=change):
                            await self._entity_exchange(product, mode, whole, stage, change)

    async def _entity_exchange(self, product, mode, whole, stage, change):
        entity = self.vacuum(product, mode)
        c = entity.coordinator
        c.map_data.rooms.append(proto.NarwalRoom(2, "Study", 5, 1))
        templates = {1: b"\x08\x01", 2: b"\x08\x02"}
        c.clean_plans = [proto.NarwalCleanPlan(1, 1, templates)]
        reader = asyncio.StreamReader()
        writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
        modern = mode != 1
        suffix = "clean/start_clean" if modern else "clean/easy_clean/start"
        topic = f"/{product}/{c.device_id}/{suffix}"
        reader.feed_data(bytes.fromhex("2003000000") + packet(0x90, BROADCAST))
        if modern:
            reader.feed_data(packet(0x90, OK) + reply(REQUEST, topic=topic + "/response"))
        reader.feed_eof()
        reached = []

        async def mutate(point):
            if point != stage:
                return
            await asyncio.sleep(0)
            reached.append(point)
            self.assertIn((product, c.device_id), mqtt._PENDING_STARTS)
            if change == "revision":
                c.map_data.revision += 1
            elif change == "unchanged":
                c.map_data.rooms.reverse()
            else:
                setattr(c.map_data.rooms[0], change, "Dining" if change == "name" else 9)

        async def discover():
            await mutate("broker")
            return "mqtts://example.invalid:8883"

        async def connect(*args, **kwargs):
            await mutate("connect")
            return reader, writer

        read = reader.readexactly

        async def readexactly(size):
            data = await read(size)
            if data == (OK if modern else BROADCAST):
                await mutate("suback")
            return data

        reader.readexactly = readexactly
        c.client.async_get_broker_url = AsyncMock(side_effect=discover)
        with (
            patch.object(asyncio, "open_connection", AsyncMock(side_effect=connect)) as open_socket,
            patch.object(mqtt.ssl, "create_default_context", return_value=object()),
            patch.object(mqtt.uuid, "uuid4", side_effect=["session", REQUEST]),
        ):
            start = entity.async_start() if whole else entity.async_clean_segments(["2"])
            if change == "unchanged":
                await start
                c.async_request_refresh.assert_awaited_once()
            else:
                with self.assertRaisesRegex(API.NarwalCloudError, "map changed; start not sent") as failure:
                    await start
                self.assertIsInstance(failure.exception.__cause__, mqtt.NarwalMqttError)
                c.async_request_refresh.assert_not_awaited()
        self.assertEqual(reached, [stage])
        c.client.async_get_broker_url.assert_awaited_once()
        open_socket.assert_awaited_once()
        writer.close.assert_called_once()
        writer.wait_closed.assert_awaited_once()
        self.assertNotIn((product, c.device_id), mqtt._PENDING_STARTS)
        frames = [call.args[0] for call in writer.write.call_args_list]
        self.assertEqual(frames[-1], b"\xe0\x00")
        publishes = [frame for frame in frames if frame[0] >> 4 == 3]
        if change != "unchanged":
            self.assertEqual(publishes, [])
            return
        self.assertEqual(len(publishes), 1)
        ids = [1, 2] if whole else [2]
        body = (mqtt._start_clean_body(ids, map_id=42, mode=mode, product_id=product)
                if modern else mqtt._easy_clean_body(ids, room_templates=templates,
                                                     require_room_templates=True))
        payload = mqtt._task_payload("client", topic + "/response" if modern else "",
                                     body, request_id=REQUEST)
        self.assertEqual(publishes[0], packet(0x30, mqtt._field(topic) + b"\x00" + payload))


if __name__ == "__main__":
    unittest.main(verbosity=2)