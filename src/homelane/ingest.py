"""Intake for region probes.

One probe is one tilde separated line::

    player~home~cand~rtt~hops~state

A player is a handle such as ``P-0412``.  The candidate has to be a region the
fleet runs nodes in, and probing your own home tells the router nothing, so that
line is refused under ``bad_cand`` (the candidate column) rather than counted
as a cheap candidate.  A line is taken whole or refused under the code of the
first rule it broke.

Every inspected raw line costs one ledger unit; a line that becomes a record
costs one more unit for the parsed row.  Refused lines never reach the index,
so they cost nothing downstream.
"""

from __future__ import annotations

import re

from . import HOP_WEIGHT, HOMES, REGIONS, STATES, Ledger

RTT_LO = 5
RTT_HI = 400
HOPS_LO = 1
HOPS_HI = 12

_PLAYER = re.compile(r"^P-[0-9]{4}$")

#: Refusal codes in first-rule-broken order.
CODES = ("bad_fields", "bad_player", "bad_home", "bad_cand",
         "bad_rtt", "bad_hops", "bad_state")


def cost_of(rtt, hops):
    """What one candidate would cost a session on that route."""
    return rtt + HOP_WEIGHT * hops


def read(lines, ledger=None):
    """Turn raw lines into accepted rows; returns ``(records, reasons)``.

    ``reasons`` maps every refusal code that fired to how many lines broke it;
    the sum of its values is exactly the number of refused lines.
    """
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        # One action to take the raw line and split it into fields.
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
        # Probing the region the player already belongs to is a waste: refuse it
        # in the candidate column so it can never masquerade as the cheapest.
        if cand == home:
            refuse("bad_cand")
            continue
        if not rtt.isdigit():
            refuse("bad_rtt")
            continue
        rtt_value = int(rtt)
        if not RTT_LO <= rtt_value <= RTT_HI:
            refuse("bad_rtt")
            continue
        if not hops.isdigit():
            refuse("bad_hops")
            continue
        hops_value = int(hops)
        if not HOPS_LO <= hops_value <= HOPS_HI:
            refuse("bad_hops")
            continue
        if state not in STATES:
            refuse("bad_state")
            continue
        # One more action to materialise the validated record.
        ledger.spend(1)
        records.append({
            "id": len(records),
            "player": player,
            "home": home,
            "region": cand,
            "rtt": rtt_value,
            "hops": hops_value,
            "state": state,
            "cost": cost_of(rtt_value, hops_value),
        })
    return records, reasons
