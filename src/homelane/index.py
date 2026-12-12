"""Home region assignments over accepted probes.

A player arrives as several probes and has to leave as one, so the table folds
each player down to the cheapest *live* candidate: lowest ``cost`` wins, and
equal costs fall to the lexicographically smaller region name.  A dead probe is
accepted into the raw store but is never a candidate and never takes a player.

The assignments are then filed under the region that won and ordered
``(cost, player, id)`` ascending, so a reader can walk a region from its
cheapest route and stop at the first row past the ceiling or once its take is
full.

The payload is one compact deterministic document: rows are positional arrays,
the region table is the only map and no wall-clock value is ever written, so
two builds of the same batch -- and a serialize/deserialize/serialize round
trip -- produce byte-identical output.
"""

from __future__ import annotations

import json

from . import DEAD, Ledger

_MAGIC = "HL6"
_FORMAT = 1
_FIELDS = ("id", "player", "home", "region", "rtt", "hops", "state", "cost")
#: Short document keys, kept stable because :func:`deserialize` reads them.
_K_MAGIC = "m"
_K_FORMAT = "v"
_K_FIELDS = "f"
_K_ROWS = "r"
_K_POSTINGS = "p"


def assign(records, ledger=None):
    """Fold every player down to its cheapest live candidate.

    Ties on cost are settled by region name (matching the independent reading);
    an exact equal ``(cost, region)`` keeps the earlier arrival.  Returned rows
    follow the order in which players first appear.
    """
    ledger = ledger if ledger is not None else Ledger()
    best = {}
    order = []
    for record in records:
        ledger.spend(1)  # one probe row folded
        if record["state"] == DEAD:
            continue
        player = record["player"]
        held = best.get(player)
        if held is None:
            best[player] = record
            order.append(player)
        elif (record["cost"], record["region"]) < (held["cost"], held["region"]):
            best[player] = record
    return [best[player] for player in order]


def order_key(record):
    """Order inside a region: cheapest first, then player, then arrival id."""
    return (record["cost"], record["player"], record["id"])


def build(records, ledger=None):
    """Assign every player and rank the assignments of each region."""
    ledger = ledger if ledger is not None else Ledger()
    rows = assign(records, ledger)
    buckets = {}
    for record in rows:
        ledger.spend(1)  # one assignment filed into its region bucket
        buckets.setdefault(record["region"], []).append(record)
    postings = {}
    for region in sorted(buckets):
        group = buckets[region]
        group.sort(key=order_key)
        postings[region] = [row["id"] for row in group]
    ledger.spend(len(rows))  # one action per published assignment
    return {
        "records": rows,
        "all_records": list(records),
        "records_by_id": {record["id"]: record for record in records},
        "postings": postings,
        "vocab": sorted(postings),
    }


def serialize(index):
    """Write the assignments out as compact, deterministic bytes."""
    payload = {
        _K_MAGIC: _MAGIC,
        _K_FORMAT: _FORMAT,
        _K_FIELDS: list(_FIELDS),
        _K_ROWS: [[row[name] for name in _FIELDS] for row in index["records"]],
        _K_POSTINGS: {
            region: list(ids)
            for region, ids in sorted(index["postings"].items())
        },
    }
    return json.dumps(
        payload,
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")


def deserialize(data):
    """Rebuild the assignments from :func:`serialize` output."""
    if isinstance(data, memoryview):
        data = data.tobytes()
    payload = json.loads(bytes(data).decode("utf-8"))
    if payload.get(_K_MAGIC) != _MAGIC:
        raise ValueError("unknown payload")
    names = payload.get(_K_FIELDS) or list(_FIELDS)
    records = [dict(zip(names, row)) for row in payload[_K_ROWS]]
    postings = {region: list(ids) for region, ids in payload[_K_POSTINGS].items()}
    return {
        "records": records,
        "all_records": list(records),
        "records_by_id": {row["id"]: row for row in records},
        "postings": postings,
        "vocab": sorted(postings),
    }
