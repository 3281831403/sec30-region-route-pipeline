"""Home region assignments for one player fleet.

Stages pass plain dicts around; these shapes are the frozen contract:

    Record = {"id": int, "player": str, "home": str, "region": str, "rtt": int,
              "hops": int, "state": str, "cost": int}
    Hit    = the same keys as Record
    Spec   = {"region": str, "ceiling": int, "take": int}

One line is one probe of one candidate region, so a player arrives as several
lines and leaves as one: the candidate with the lowest ``cost`` takes the
player, and two candidates that cost the same are split by the region name.  A
probe that came back dead is recorded but never carries a player anywhere.

``cost`` is what a session would spend on that candidate: the round trip plus
nine for every hop between the edge and the game node.

Every stage charges the ledger it was handed and nothing else; a call without
one bills a throw-away ledger, so no total survives between calls.
"""

from __future__ import annotations

__all__ = ["Ledger", "HOMES", "REGIONS", "STATES", "DEAD", "__version__"]

__version__ = "6"

HOMES = ("eu", "na", "apac", "sa")

REGIONS = ("eu", "na", "apac", "sa", "me")

STATES = ("probe", "settled", "dead")

DEAD = "dead"

HOP_WEIGHT = 9


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Ledger(units=%d)" % self.units
