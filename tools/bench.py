"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from homelane import Ledger, index, pipeline  # noqa: E402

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


def block_intake():
    lines = batch_with_rejects(21, CORPUS, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", MERGE_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, CORPUS, BAD)
    assignments = assign_reference(parse_reference(lines))
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"],
                         reference_hits(assignments, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", PICK_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, CORPUS, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", PICK_ONE_MAX)]


def block_warm():
    lines = batch_with_rejects(45, CORPUS, BAD)
    assignments = assign_reference(parse_reference(lines))
    warm = pipeline.build(lines, capacity=CAPACITY)
    specs = [spec_at(REGIONS[i % 4], CEILINGS[i % 4], 4) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in specs]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in specs]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(specs, second)
                if ids(hits) != ids(reference_hits(assignments, spec)))
    return [
        ("warm ratio",
         round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO_MAX),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_CORPUS, LARGE_BAD)
    assignments = assign_reference(parse_reference(lines))
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in make_specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"],
                         reference_hits(assignments, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_PICK_MAX),
        ("tenfold lines", len(large["index"]["all_records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_CORPUS, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in make_specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", LARGE_MEM_MAX)]


def block_faulty():
    faulty = pipeline.build(bad_lines())
    report = pipeline.summarize(faulty)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, CORPUS), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0,
         "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception as exc:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    measured = rows()
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
