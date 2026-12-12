"""Question checking and assignment assembly.

A question names one region, a ceiling on the route cost and a take.  The check
is strict: the spec must be a plain mapping with exactly those three keys, a
region the fleet runs nodes in, a real (non-boolean) integer ceiling inside the
cost scale and a real integer take in the window ``1..12``.  A refused question
never reaches assembly: it spends no ledger unit, moves no counter and warms no
store.

Assembly walks a region's postings, which are already ranked by
``(cost, player, id)``, so the first route past the ceiling ends the walk and a
full take ends it even earlier.  Every inspected posting costs one ledger unit
and a cache miss costs one dispatch unit; a cache hit is free.
"""

from __future__ import annotations

from . import REGIONS, Ledger

TAKE_MIN = 1
TAKE_MAX = 12
CEILING_MIN = 0
CEILING_MAX = 2000


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != {"region", "ceiling", "take"}:
        return False, "bad_fields"
    region = spec["region"]
    ceiling = spec["ceiling"]
    take = spec["take"]
    if not isinstance(region, str) or region not in REGIONS:
        return False, "bad_region"
    # bool is a subclass of int: a True/False ceiling or take is a type error.
    if isinstance(ceiling, bool) or not isinstance(ceiling, int):
        return False, "bad_ceiling"
    if not CEILING_MIN <= ceiling <= CEILING_MAX:
        return False, "bad_ceiling"
    if isinstance(take, bool) or not isinstance(take, int):
        return False, "bad_take"
    if not TAKE_MIN <= take <= TAKE_MAX:
        return False, "bad_take"
    return True, ""


def _hit(record):
    return {"id": record["id"],
            "player": record["player"],
            "home": record["home"],
            "region": record["region"],
            "rtt": record["rtt"],
            "hops": record["hops"],
            "state": record["state"],
            "cost": record["cost"]}


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["region"], spec["ceiling"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        # Cache.fetch already returns an isolated copy.
        return cached
    ledger.spend(1)  # dispatch / miss bookkeeping
    ceiling = spec["ceiling"]
    take = spec["take"]
    rows = []
    by_id = index["records_by_id"]
    for rid in index["postings"].get(spec["region"], ()):
        ledger.spend(1)  # one ranked route inspected
        record = by_id[rid]
        if record["cost"] > ceiling:
            # Postings are cost ascending; every later route is pricier.
            break
        rows.append(_hit(record))
        if len(rows) >= take:
            break
    cache.store(key, rows)
    # The cache keeps its own copy; ``rows`` is the caller's fresh answer.
    return rows
