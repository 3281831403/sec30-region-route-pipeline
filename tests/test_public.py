"""Home region assignments.

Targets:
  accuracy      overlap against an independent reading, assignment order exact
  latency       pick units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, table and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

NAME = "sec30-region-route-pipeline"
CORPUS = 380
BAD = 24
QUERIES = 30
CAPACITY = 8

LARGE_CORPUS = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300

ACC_MIN = 0.95
PICK_MAX = 161
PICK_ONE_MAX = 63
WARM_RATIO_MAX = 0.05
BYTES_MAX = 2912
MERGE_MAX = 1893
LARGE_PICK_MAX = 1749
LARGE_MEM_MAX = 2177875
ACCEPTED = 356
LARGE_ACCEPTED = 3560

CAPACITIES = (0, 2, 4, 6)

HOMES = ('eu', 'na', 'apac', 'sa')
REGIONS = ('eu', 'na', 'apac', 'sa', 'me')
STATES = ('probe', 'settled', 'dead')
DEAD = 'dead'
HOP_WEIGHT = 9
PLAYERS = tuple('P-%04d' % n for n in range(0, 400, 7))
RTT = (5, 18, 32, 55, 74, 96, 130, 168, 210, 255, 300, 340, 380, 400)
HOPS = (1, 2, 3, 4, 5, 6, 8, 10, 12)
CEILINGS = (120, 260, 400, 600)
TAKE_MAX = 12

BAD_LINES = [
    'no-tildes-here',
    'P-0412~eu~na~88~3',
    'P-0412~eu~na~88~3~probe~extra',
    'P-412~eu~na~88~3~probe',
    'P-04122~eu~na~88~3~probe',
    'Q-0412~eu~na~88~3~probe',
    'P_0412~eu~na~88~3~probe',
    '~eu~na~88~3~probe',
    'P-0412~EU~na~88~3~probe',
    'P-0412~pluto~na~88~3~probe',
    'P-0412~eu~Pluto~88~3~probe',
    'P-0412~eu~eu~88~3~probe',
    'P-0412~eu~na~4~3~probe',
    'P-0412~eu~na~401~3~probe',
    'P-0412~eu~na~x~3~probe',
    'P-0412~eu~na~~3~probe',
    'P-0412~eu~na~88~0~probe',
    'P-0412~eu~na~88~13~probe',
    'P-0412~eu~na~88~-1~probe',
    'P-0412~eu~na~88~3~',
    'P-0412~eu~na~88~3~Probe',
    'P-0412~eu~na~88~3~idle',
    'P-0412~eu~na~88~3~probe;',
    'P-0412~eu~na~88.0~3~probe',
]

MALFORMED = BAD_LINES * 2

_PLAYER = re.compile(r"^P-[0-9]{4}$")

FIELDS = ('id', 'player', 'home', 'region', 'rtt', 'hops', 'state', 'cost')

EXPECTED_FIELDS = {
    "accepted",
    "rejected",
    "reject_reasons",
    "players",
    "regions",
    "asks",
    "shown",
    "cache_hits",
    "cache_misses",
    "top_regions",
    "version",
}

CODES = ('bad_fields', 'bad_player', 'bad_home', 'bad_cand', 'bad_rtt', 'bad_hops',
         'bad_state')


def make_lines(seed, n):
    """Deterministic batch of well formed region probes."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        player = rng.choice(PLAYERS)
        home = rng.choice(HOMES)
        cand = rng.choice([name for name in REGIONS if name != home])
        out.append("~".join((player, home, cand, str(rng.choice(RTT)),
                             str(rng.choice(HOPS)), rng.choice(STATES))))
    return out


def bad_lines():
    """Broken lines spread over the seven refusal codes."""
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    """A batch of ``total`` lines that carries ``broken`` broken ones."""
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def dead_variant(seed, n):
    """The batch with every probe reported dead."""
    out = []
    for line in make_lines(seed, n):
        parts = line.split("~")
        parts[5] = DEAD
        out.append("~".join(parts))
    return out


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("~")
        if len(parts) != 6:
            continue
        player, home, cand, rtt, hops, state = parts
        if not _PLAYER.match(player):
            continue
        if home not in HOMES:
            continue
        if cand not in REGIONS:
            continue
        if cand == home:
            continue
        if not rtt.isdigit():
            continue
        rtt = int(rtt)
        if not 5 <= rtt <= 400:
            continue
        if not hops.isdigit():
            continue
        hops = int(hops)
        if not 1 <= hops <= 12:
            continue
        if state not in STATES:
            continue
        records.append({
            "id": len(records),
            "player": player,
            "home": home,
            "region": cand,
            "rtt": rtt,
            "hops": hops,
            "state": state,
            "cost": rtt + HOP_WEIGHT * hops,
        })
    return records


def assign_reference(records):
    """One route per player: cheapest live candidate, ties by region name."""
    best = {}
    for row in records:
        if row["state"] == DEAD:
            continue
        held = best.get(row["player"])
        if held is None or (row["cost"], row["region"]) < (held["cost"], held["region"]):
            best[row["player"]] = row
    return list(best.values())


def sort_key(row):
    return (row['cost'], row['player'], row['id'])


def reference_hits(assignments, spec):
    hits = [
        {name: row[name] for name in FIELDS}
        for row in assignments
        if row["region"] == spec["region"] and row["cost"] <= spec["ceiling"]
    ]
    hits.sort(key=sort_key)
    return hits[: spec["take"]]


def spec_at(region, ceiling, take):
    return {"region": region, "ceiling": ceiling, "take": take}


def make_specs(seed, n, take=4):
    rng = random.Random(seed)
    return [spec_at(rng.choice(REGIONS), rng.choice(CEILINGS), take)
            for _ in range(n)]


def f1(got, want):
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"region": REGIONS[0], "ceiling": CEILINGS[1]},
    {"region": REGIONS[0], "ceiling": CEILINGS[1], "take": 4, "extra": 1},
    {"region": "", "ceiling": CEILINGS[1], "take": 4},
    {"region": "mars", "ceiling": CEILINGS[1], "take": 4},
    {"region": REGIONS[0].upper(), "ceiling": CEILINGS[1], "take": 4},
    {"region": REGIONS[0], "ceiling": -1, "take": 4},
    {"region": REGIONS[0], "ceiling": 2001, "take": 4},
    {"region": REGIONS[0], "ceiling": True, "take": 4},
    {"region": REGIONS[0], "ceiling": CEILINGS[1], "take": True},
    {"region": REGIONS[0], "ceiling": CEILINGS[1], "take": 0},
    {"region": REGIONS[0], "ceiling": CEILINGS[1], "take": TAKE_MAX + 1},
    {"region": None, "ceiling": CEILINGS[1], "take": 4},
]


from homelane import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert sum(report["reject_reasons"].values()) == BAD
    assert report["players"] == len(assign_reference(parse_reference(make_lines(11, 46))))


def test_hit_shape_and_order():
    lines = make_lines(12, 120)
    assignments = assign_reference(parse_reference(lines))
    state = pipeline.build(lines)
    spec = spec_at(REGIONS[0], CEILINGS[3], 4)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list)
    assert hits
    assert len(hits) <= 4
    for row in hits:
        assert set(row) == set(FIELDS)
        assert row["region"] == REGIONS[0]
        assert isinstance(row["id"], int) and not isinstance(row["id"], bool)
        assert row["cost"] == row["rtt"] + HOP_WEIGHT * row["hops"]
    assert hits == reference_hits(assignments, spec)


def test_ceiling_ends_the_run():
    lines = make_lines(13, 160)
    assignments = assign_reference(parse_reference(lines))
    state = pipeline.build(lines)
    for ceiling in CEILINGS:
        spec = spec_at(REGIONS[1], ceiling, 12)
        want = reference_hits(assignments, spec)
        assert ids(pipeline.search(state, spec)["hits"]) == ids(want), ceiling
        assert all(row["cost"] <= ceiling for row in want)


def test_broken_lines_stay_out_of_the_payload():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    assert report["players"] == len(assign_reference(parse_reference(good)))


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "6"
    assert report["accepted"] == 40
    assert isinstance(report["top_regions"], list)
    assert len(report["top_regions"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
