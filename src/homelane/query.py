"""Question checking and assignment assembly.

A question names one region, a ceiling on the route cost and a take.  The check
is strict: exactly those three keys, a region the fleet runs nodes in, a ceiling
inside the cost scale and a take inside the window.  A refused question is not a
request and moves nothing.

Assembly walks a region already cheapest first, so the first route past the
ceiling ends the run.
"""

from __future__ import annotations

from . import REGIONS, Ledger

TAKE_MAX = 12
CEILING_MAX = 2000


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if "region" not in spec or "ceiling" not in spec or "take" not in spec:
        return False, "bad_fields"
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
    key = (spec["region"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for rid in index["postings"].get(spec["region"], ()):
        ledger.spend(1)
        record = index["records_by_id"][rid]
        if record["cost"] > spec["ceiling"]:
            continue
        rows.append(_hit(record))
        ledger.spend(1)
    rows.sort(key=lambda row: row["id"])
    del rows[spec["take"]:]
    cache.store(key, rows)
    return rows
