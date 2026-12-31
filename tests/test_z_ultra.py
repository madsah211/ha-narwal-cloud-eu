"""Offline Z Ultra fixtures. No robot, credentials or MQTT broker required."""

import asyncio
import hashlib
import itertools
import unittest

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import test_z10_transport as wire
from test_z10_transport import API, mqtt, packet, proto

ULTRA = "hEA7OEshlx"


class Ultra(unittest.TestCase):
    def test_reference(self):
        # Unfiltered length-prefixed bodies, jverret1989/Narwal-Cloud v0.28.26
        # advanced_protocol.start_payload, uniform settings for the selected rooms.
        digest = hashlib.sha256()
        for mode, (mid, rooms), fan, water, cycles in itertools.product(
            range(2, 6), [(1, [1]), (130, [131, 2])], range(1, 4), range(1, 4), (1, 2)
        ):
            self.assertTrue(mqtt.uses_start_clean(ULTRA, mode))
            body = mqtt._start_clean_body(rooms, map_id=mid, mode=mode, product_id=ULTRA,
                                          suction=fan, humidity=water, cycles=cycles)
            digest.update(len(body).to_bytes(2, "big") + body)
        self.assertEqual(digest.hexdigest(), "becbf0ffa4999bbc65e032384f5f613927e71684697d7f7b5717d6cb85c2061e")
        for mode in (0, 1, 6):
            self.assertFalse(mqtt.uses_start_clean(ULTRA, mode))
        for product in (ULTRA.lower(), "YJCC012", "cUlfJN5JYP", "unknown"):
            self.assertFalse(mqtt.uses_start_clean(product, 2))


    def test_bad_settings(self):
        for change in (dict(mode=1), dict(mode=6), dict(mode=2.0), dict(map_id=0),
                       dict(map_id=2**31), dict(cycles=3), dict(suction=True),
                       dict(room_ids=[1, 1]), dict(room_ids=[2**31]), dict(room_ids=[])):
            with self.assertRaises(ValueError):
                mqtt._start_clean_body(**(dict(product_id=ULTRA, mode=2, map_id=42,
                                                room_ids=[1]) | change))


i = mqtt._protobuf_varint
msg = mqtt._protobuf_message
MAP = 'map/get_map'
STATUS = 'status/get_device_base_status'
START = 'clean/start_clean'
ROOM = msg(12, i(1, 1) + i(2, 4) + msg(3, b'Room') + i(8, 1))
ROOM2 = msg(12, i(1, 2) + i(2, 4) + msg(3, b'Other') + i(8, 1))
SAVED = i(1, 42) + i(4, 1) + i(5, 1) + msg(17, b'grid') + ROOM
IDLE = i(11, 3) + i(30, 42) + msg(3, i(1, 1))
READY = IDLE + i(23, 1) + i(24, 1)


async def picker(entity):
    with patch.dict(entity.async_get_segments.__func__.__globals__, {'Segment': SimpleNamespace}):
        return [room.id for room in await entity.async_get_segments()]


class Wire(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, *, mode=2, whole=False, saved=SAVED, status=READY, ack=1,
                       expected=None, sent=2, change=False, segments=None, deny=0, read=False,
                       two=False, stale=None, order=(1,)):
        entity = wire.StartEntryPoints.vacuum(ULTRA, mode)
        c = entity.coordinator
        rooms = (proto.NarwalRoom(1, 'Room', 4, 1),)
        if two:
            rooms += (proto.NarwalRoom(2, 'Other', 4, 1),)
        current = proto.NarwalMap(revision=42, rooms=rooms)
        c.map_data = stale or current
        options = await picker(entity)
        if segments is None:
            segments = [options[n - 1] for n in order]
        expected_ids = [r.room_id for r in rooms] if whole else list(order)
        c.map_data = current
        reader = asyncio.StreamReader()
        reader.feed_data(b'\x20\x03\x00\x00\x00')
        writer = Mock(drain=AsyncMock(), wait_closed=AsyncMock())
        topics = []
        correlations = set()

        def write(frame):
            _, pos = proto.read_varint(frame, 1)
            data = frame[pos:]
            if frame[0] == 0x82:
                pid = int.from_bytes(data[:2], 'big')
                if pid == 65534:
                    reader.feed_data(packet(0x90, wire.BROADCAST))
                else:
                    if change and pid == 3:
                        c.map_data = proto.NarwalMap(revision=43)
                    reader.feed_data(packet(0x90, data[:2] + bytes([0, 128 if deny == pid else 0])))
            if frame[0] != 0x30:
                return
            topic = mqtt._mqtt_publish_topic(data)
            suffix = topic.removeprefix(f'/{ULTRA}/robot/')
            self.assertEqual(suffix, (MAP, STATUS, START)[len(topics)])
            topics.append(suffix)
            response = topic + '/response'
            p = 2 + len(topic)
            size, p = proto.read_varint(data, p)
            props = data[p:p + size]
            prefix = b'\x08' + mqtt._field(response) + b'\x09'
            self.assertTrue(props.startswith(prefix))
            corr = props[len(prefix) + 2:]
            self.assertEqual(len(corr), int.from_bytes(props[len(prefix):len(prefix)+2], 'big'))
            self.assertNotIn(corr, correlations)
            correlations.add(corr)
            fields = proto.decode_fields(corr)
            self.assertEqual([x.number for x in fields], [1, 3, 4])
            self.assertEqual(len(fields[0].value), 36)
            self.assertEqual(fields[1].value, 0)
            self.assertGreater(fields[2].value, 0)
            header, body = proto.unwrap_transport(data[p + size:])
            self.assertEqual(header, msg(1, b'client') + msg(2, b'client'))
            self.assertEqual(body, mqtt._start_clean_body(expected_ids, map_id=42, mode=mode,
                             product_id=ULTRA) if suffix == START else b'')
            prop = props[len(prefix)-1:]

            def answer(ps, result, flag=0x30, path=response):
                reader.feed_data(packet(flag, mqtt._field(path) + mqtt._varint(len(ps))
                                        + ps + b'\x01\x00' + result))

            if suffix == START:
                for ps in (b'', prop[:-1] + bytes([corr[-1] ^ 1]), prop + prop, prop + b'\x03'):
                    answer(ps, i(1, 1))
                answer(prop, i(1, 1), 0x31)
                answer(prop, i(1, 1), path=response + '/other')
                answer(prop, i(1, 1) + i(1, 1))
                if ack is None:
                    reader.feed_eof()
                else:
                    answer(prop, i(1, ack))
            else:
                answer(prop, i(1, 1) + msg(2, saved if suffix == MAP else status))

        writer.write.side_effect = write
        with (patch.object(asyncio, 'open_connection', AsyncMock(return_value=(reader, writer))) as connect,
              patch.object(mqtt.ssl, 'create_default_context', return_value=object())):
            async def run():
                if read:
                    data = await c.client.async_get_map('robot', ULTRA)
                    self.assertEqual(data.rooms, c.map_data.rooms)
                elif whole:
                    await entity.async_start()
                else:
                    await entity.async_clean_segments(segments)

            if expected:
                with self.assertRaisesRegex(API.NarwalCloudError, expected):
                    await run()
            else:
                await run()
        self.assertEqual(topics, [MAP, STATUS, START][:sent])
        self.assertLessEqual(connect.await_count, 1)
        if connect.await_count:
            writer.close.assert_called_once()
        self.assertFalse(mqtt._PENDING_STARTS)

    async def test_complete_commands(self):
        await self.exercise(read=True, sent=1)
        for mode in range(2, 6):
            for whole in (False, True):
                await self.exercise(mode=mode, whole=whole, sent=3)
        await self.exercise(status=IDLE, sent=3)

    async def test_stale_selection(self):
        for mid, label in ((41, 'Room'), (42, 'Else')):
            old = proto.NarwalMap(revision=mid, rooms=(proto.NarwalRoom(1, label, 4, 1),))
            with self.subTest(mid=mid):
                await self.exercise(stale=old, expected='room', sent=0)
        await self.exercise(segments=['1'], expected='room', sent=0)
        await self.exercise(order=(1, 1), expected='room', sent=0)

    async def test_other_pickers(self):
        for product in ('tPQJmoIbEC', 'OlkUn3oUCu', 'cUlfJN5JYP', 'unknown'):
            entity = wire.StartEntryPoints.vacuum(product, 2)
            entity.coordinator.map_data = proto.NarwalMap(
                revision=42, rooms=(proto.NarwalRoom(1, 'Room', 4, 1),))
            self.assertEqual(await picker(entity), ['1'])

    async def test_multiple_rooms(self):
        saved = SAVED + ROOM2
        await self.exercise(two=True, saved=saved, order=(2, 1), sent=3)
        await self.exercise(two=True, saved=saved, whole=True, sent=3)
        restricted = saved + msg(9, i(5, 1) + i(4, 2))
        await self.exercise(two=True, saved=restricted, sent=3)
        await self.exercise(two=True, saved=restricted, whole=True, expected='Restricted', sent=1)
        await self.exercise(two=True, saved=restricted, order=(1, 2), expected='Restricted', sent=1)

    async def test_unknown_restriction_on_unselected_room(self):
        saved = SAVED + ROOM2 + msg(9, i(5, 3) + i(4, 2))
        await self.exercise(two=True, saved=saved, expected='Unknown', sent=1)

    async def test_no_fallback(self):
        for mode in (0, 1, 6):
            for whole in (False, True):
                await self.exercise(mode=mode, whole=whole, expected='manual', sent=0)
        for segments in ([], ['1','2'], ['1','1'], ['1','x']):
            await self.exercise(segments=segments, expected='room', sent=0)

    async def test_bad_preflight(self):
        for data in (SAVED + ROOM, ROOM + i(1,42), SAVED + i(37,1), SAVED + i(19,1), SAVED + msg(9,i(4,1)),
                     SAVED + msg(9,i(5,1)), SAVED + msg(9,i(5,3)), SAVED + i(9,1),
                     SAVED.replace(b'Room', b'Else'), SAVED + i(1,42)):
            await self.exercise(saved=data, expected='not sent', sent=1)
        for status in (READY + msg(32,i(1,2)), READY + msg(32,i(1,1)+i(2,1)),
                       READY + msg(1,b''), i(11,2)+i(30,42), READY + i(30,43),
                       i(11,1)+i(30,42)+msg(3,i(1,1)), i(11,2)+i(30,43)+msg(3,i(1,1))):
            await self.exercise(status=status, expected='not sent')
        for mode in (3, 4, 5):
            await self.exercise(mode=mode, status=IDLE, expected='water tanks')
        await self.exercise(change=True, expected='map changed')

    async def test_overlapping_starts(self):
        entity = wire.StartEntryPoints.vacuum(ULTRA, 2)
        c = entity.coordinator
        entered = asyncio.Event()
        hold = asyncio.Event()

        async def broker():
            entered.set()
            await hold.wait()

        c.client.async_get_broker_url = broker
        first = asyncio.create_task(entity.async_start())
        try:
            await asyncio.wait_for(entered.wait(), 1)
            with self.assertRaisesRegex(API.NarwalCloudError, 'already'):
                await asyncio.wait_for(entity.async_clean_segments(['1']), 1)
        finally:
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
        self.assertFalse(mqtt._PENDING_STARTS)

    async def test_ack(self):
        await self.exercise(ack=2, expected='rejected', sent=3)
        await self.exercise(ack=None, expected='unknown', sent=3)
        for n in (1, 2, 3):
            await self.exercise(deny=n, expected='Narwal', sent=n-1)


if __name__ == '__main__':
    unittest.main()
