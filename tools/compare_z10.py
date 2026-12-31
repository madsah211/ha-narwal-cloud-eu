"""Offline comparison only. No HA, network calls to robots or MQTT connections.

Usage: python tools/compare_z10.py <sjmotew checkout> <jverret checkout> <nadavbau checkout>
Use the pinned revisions below and Python 3.13 with bbpb==1.4.2, protobuf==5.29.6,
cryptography. The test only loads reviewed builder definitions from git objects.
External projects are reference implementations, NOT a Z10 firmware emulator.
"""
from __future__ import annotations

import ast
import itertools
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SJ = '7d79db86f0e60fe9d54a927ade6828f4e05a0b13'
JV = '3959376dea35620efef69d5a0a9486201ea32fc7'
NB = '01fda8680f6af9fa6fd90542051b5750a78e7d2c'
PRODUCT = 'tPQJmoIbEC'


def source(repo, commit, file):
    return subprocess.check_output(['git', '-C', repo, 'show', commit + ':' + file]).decode()


def definitions(text, names, env):
    tree = ast.parse(text)
    selected = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            name = getattr(node.targets[0], 'id', None)
        else:
            name = getattr(node, 'name', None)
        if name in names:
            selected.append(node)
    assert len(selected) == len(names)
    exec(compile(ast.Module(body=selected, type_ignores=[]), '<reference>', 'exec'), env)


def references(sj, jv, nb):
    s = {}
    exec('from dataclasses import dataclass; from enum import IntEnum', s)
    definitions(source(sj, SJ, 'narwal_client/const.py'),
                {'WorkMode', 'FanLevel', 'MopHumidity', 'MopStrengthLevel', 'CleaningRoute'}, s)
    client = source(sj, SJ, 'narwal_client/client.py')
    definitions(client, {'RoomCleanSettings'}, s)
    cls = next(n for n in ast.parse(client).body if getattr(n, 'name', '') == 'NarwalClient')
    cls.body = [n for n in cls.body if getattr(n, 'name', '') in {
        '_clean_param_for_settings', '_task_type_for_settings', '_build_start_clean_payload'}
        or getattr(getattr(n, 'target', None), 'id', None) == '_WORK_MODE_PARAM'
        or (isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == '_CUSTOM_CLEAN_TASK_TYPE')]
    assert len(cls.body) == 5
    exec(compile(ast.Module(body=[cls], type_ignores=[]), '<builder>', 'exec'), s)
    j = {}
    definitions(source(jv, JV, 'live_protocol.py'), {'pb_int', 'encode_varint'}, j)
    definitions(source(jv, JV, 'advanced_protocol.py'),
                {'MODES', 'start_payload', 'validate_room_preferences', 'blob'}, j)
    base = 'custom_components/narwal/narwal_client/'
    mod = ModuleType('_offline_ref.schema')
    sys.modules[mod.__name__] = mod
    exec(source(nb, NB, base + 'schema.py'), vars(mod))
    p = {'__package__': '_offline_ref'}
    exec(source(nb, NB, base + 'proto.py'), p)
    return s['NarwalClient']()._build_start_clean_payload, s['WorkMode'], j['start_payload'], p['decode']


def relevant(t):
    return (t['mapId'], t['taskType'], [(i['zone'], i['order'],
            {k: v for k, v in i['param'].items() if k in ('mode', 'sweepTime', 'mopTime', 'sweepMopSyncTime')
             or (k == 'fanLevel' and i['param']['mode'] != 'CLEAN_MODE_MOP')
             or (k == 'mopHumidity' and i['param']['mode'] != 'CLEAN_MODE_SWEEP')}) for i in t['items']])


def compare(root, refs):
    build, wm, cloud, decode = refs
    sys.path.insert(0, str(root / 'tests'))
    import test_z10_cleaning as z
    stats = {m: Counter() for m in range(2, 6)}
    for m, work, name in [(2, wm.VACUUM, 'Vacuum'), (3, wm.MOP, 'Mop'),
                          (4, wm.VACUUM_AND_MOP, 'Vacuum and mop'),
                          (5, wm.VACUUM_THEN_MOP, 'Vacuum then mop')]:
        count = stats[m]
        for (mid, rooms), fan, water, passes in itertools.product(
                [(1, [1]), (42, [10, 1]), (130, [130, 9, 3, 5, 6, 8, 11, 12, 14, 17])],
                range(1, 4), range(1, 4), range(1, 4)):
            actual = z.MQTT._start_clean_body(rooms, map_id=mid, mode=m, product_id=PRODUCT,
                                              suction=fan, humidity=water, cycles=passes)
            expected = bytes(build(rooms, mid, work_mode=work, fan=fan, water=water, passes=passes))
            task = decode('StartClean_Request', actual)['task']
            if not count:
                print(name, task['taskType'], task['items'][0]['param'], 'ref_hex', expected.hex())
            count['cases'] += 1
            count['exact'] += int(actual == expected)
            if passes <= 2:
                other = cloud({'map_id': mid, 'rooms': rooms, 'blocked': []}, rooms, name, fan, water, passes)
                parsed = decode('StartClean_Request', other)['task']
                assert relevant(parsed) == relevant(decode('StartClean_Request', expected)['task'])
                count['cloud_cases'] += 1
                count['cloud_semantics'] += int(relevant(task) == relevant(parsed))
        print(m, dict(count))
    bad = [m for m in (2, 3, 4) if stats[m]['cases'] != stats[m]['exact']
           or stats[m]['cloud_cases'] != stats[m]['cloud_semantics']]
    if bad:
        raise SystemExit(f'Single/sync mismatch: {bad}')
    print('Single and sync OK. Sequential is reported separately, not certified.')


if __name__ == '__main__':
    compare(ROOT, references(*sys.argv[1:]))
