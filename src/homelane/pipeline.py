"""End to end wiring for one run.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one question; ``summarize`` and ``text`` expose the
run summary.  A refused question never reaches assembly, so it cannot move a
counter, spend a query unit or warm the store.

The ledger passed to ``build`` bills intake and indexing only (the intake action
budget the receipt is checked against).  Query work is billed to the fresh
per-state ``state["budget"]`` ledger that every ``search`` shares; a build
without an explicit ledger uses a throw-away intake ledger whose total never
survives the call.
"""

from __future__ import annotations

from . import Ledger
from .cache import Cache
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, budget=None):
    """Build the state for a batch of raw lines."""
    intake_ledger = Ledger() if budget is None else budget
    records, reasons = ingest_mod.read(lines, intake_ledger)
    index_obj = index_mod.build(records, intake_ledger)
    rejected = sum(reasons.values())
    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": Cache(int(capacity)),
        # Query-side meter: starts at zero and survives across every ask.
        "budget": Ledger(),
        "stats": {
            "seen": len(lines),
            "accepted": len(records),
            "rejected": rejected,
            "reject_reasons": reasons,
            "requests": 0,
            "shown": 0,
        },
    }


def search(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "hits": [...]}``."""
    ok, reason = query_mod.check(spec)
    if not ok:
        # Refused questions leave meter, counters and cache untouched.
        return {"ok": False, "reason": reason, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, state["budget"])
    stats = state["stats"]
    stats["requests"] += 1
    stats["shown"] += len(hits)
    return {"ok": True, "reason": "", "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
