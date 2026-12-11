"""Intake for region probes.

One probe is one tilde separated line::

    player~home~cand~rtt~hops~state

A player is a handle such as ``P-0412``.  The candidate has to be a region the
fleet runs nodes in, and probing your own home tells the router nothing, so that
line is refused rather than counted as a cheap candidate.  A line is taken whole
or refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import HOMES, HOP_WEIGHT, REGIONS, STATES, Ledger

RTT_LO = 5
RTT_HI = 400
HOPS_LO = 1
HOPS_HI = 12

_PLAYER = re.compile(r"^P-[0-9]{4}$")


def cost_of(rtt, hops):
    """What one candidate would cost a session on that route."""
    return rtt + hops


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.spend(1)
        parts = line.strip().split("~")
        if len(parts) != 6:
            refuse("bad_fields")
            continue
        player, home, cand, rtt, hops, state = parts
        if not _PLAYER.match(player):
            refuse("bad_player")
            continue
        if home not in HOMES:
            refuse("bad_home")
            continue
        if cand not in REGIONS:
            refuse("bad_cand")
            continue
        if not rtt.isdigit():
            refuse("bad_rtt")
            continue
        rtt = int(rtt)
        if not RTT_LO <= rtt <= RTT_HI:
            refuse("bad_rtt")
            continue
        if not hops.isdigit():
            refuse("bad_hops")
            continue
        hops = int(hops)
        if not HOPS_LO <= hops:
            refuse("bad_hops")
            continue
        if state not in STATES:
            refuse("bad_state")
            continue
        ledger.spend(2)
        records.append({
            "id": len(records),
            "player": player,
            "home": home,
            "region": cand,
            "rtt": rtt,
            "hops": hops,
            "state": state,
            "cost": cost_of(rtt, hops),
        })
    return records, reasons
