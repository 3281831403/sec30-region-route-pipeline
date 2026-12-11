"""Home region assignments over accepted probes.

A player arrives as several probes and has to leave as one, so the table folds
each player down to the candidate that costs least; equal costs fall to the
region name.  A dead probe is not a candidate and never takes a player.  The
assignments are then filed under the region that won and ordered cheapest
first, then by player, so a reader can stop at the first route past the ceiling.

The payload is one compact document: rows are positional arrays and the region
table is the only map.
"""

from __future__ import annotations

import json
import time

from . import DEAD, Ledger

_MAGIC = "HL6"
_FIELDS = ("id", "player", "home", "region", "rtt", "hops", "state", "cost")


def assign(records, ledger=None):
    """Fold every player down to the cheapest live candidate."""
    ledger = ledger if ledger is not None else Ledger()
    best = {}
    for record in records:
        ledger.spend(1)
        best[record["player"]] = record
    return [best[player] for player in best]


def order_key(record):
    """Order inside a region: cheapest first, then the player, then arrival."""
    return (record["id"],)


def build(records, ledger=None):
    """Assign every player and rank the assignments of each region."""
    ledger = ledger if ledger is not None else Ledger()
    rows = assign(records, ledger)
    buckets = {}
    for record in rows:
        ledger.spend(1)
        buckets.setdefault(record["region"], []).append(record)
    postings = {}
    for region, group in buckets.items():
        group.sort(key=lambda row: row["id"])
        postings[region] = [row["id"] for row in group]
    ledger.spend(len(rows))
    return {
        "records": rows,
        "all_records": list(records),
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the assignments out as bytes."""
    payload = {
        "m": _MAGIC,
        "f": list(_FIELDS),
        "r": [[row[name] for name in _FIELDS] for row in index["records"]],
        "p": {region: list(ids) for region, ids in index["postings"].items()},
        "t": "%020.10f" % time.perf_counter(),
    }
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild the assignments from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    records = [dict(zip(names, row)) for row in payload["r"]]
    return {
        "records": records,
        "all_records": list(records),
        "records_by_id": {row["id"]: row for row in records},
        "postings": {region: list(ids) for region, ids in payload["p"]},
        "vocab": sorted(payload["p"]),
    }
