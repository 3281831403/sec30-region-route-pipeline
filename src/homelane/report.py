"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest landing regions.  The column set is the fixed eleven-item contract
(``EXPECTED_FIELDS`` in the bench):

    accepted, rejected, reject_reasons, players, regions, asks, shown,
    cache_hits, cache_misses, top_regions, version

The text form is the same document rendered as sorted-key JSON with no
wall-clock field, so two runs over one batch render byte-identical text.
"""

from __future__ import annotations

import json

VERSION = "6"


def build(state):
    """Collect the eleven fixed counters for one run."""
    index = state["index"]
    stats = state["stats"]
    cache_stats = state["cache"].stats()
    # One landing per player: index["records"] is the folded assignment table.
    counts = {}
    for row in index["records"]:
        region = row["region"]
        counts[region] = counts.get(region, 0) + 1
    busiest = sorted(counts, key=lambda region: (-counts[region], region))[:3]
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": dict(stats["reject_reasons"]),
        "players": len(index["records"]),
        "regions": len(index["vocab"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_regions": busiest,
        "version": VERSION,
    }


def render(report):
    """Render a summary as deterministic sorted-key JSON text."""
    return json.dumps(report, indent=1, sort_keys=True)
