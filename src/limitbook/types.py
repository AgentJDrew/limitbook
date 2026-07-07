"""Core enums and type aliases shared across the engine.

Prices are represented as ``int`` **ticks**, not ``float``. This is a
deliberate microstructure decision: real exchanges quote in fixed tick
increments (e.g. $0.01 for US equities, 0.25 index points for ES futures),
and using floats as dict/heap keys invites binary-representation bugs
(``0.1 + 0.2 != 0.3``) that silently corrupt price-level bucketing. Callers
that have "real" decimal prices should convert to ticks before submitting
orders (e.g. ``price_ticks = round(price_dollars / tick_size)``) and convert
back for display.
"""

from __future__ import annotations

from enum import Enum, IntEnum

__all__ = [
    "Side",
    "OrderType",
    "OrderStatus",
    "Price",
    "Quantity",
    "OrderId",
]

# Ticks (integer), shares/contracts (integer), and a monotonic integer id.
# Aliased for readability at call sites; not distinct runtime types.
Price = int
Quantity = int
OrderId = int


class Side(IntEnum):
    """Which side of the book an order sits on / which side an aggressor is."""

    BUY = 1
    SELL = -1

    @property
    def opposite(self) -> Side:
        return Side.SELL if self is Side.BUY else Side.BUY


class OrderType(Enum):
    """Order types supported by the engine.

    LIMIT
        Marketable against the opposite book up to ``price``; any
        unfilled remainder rests on the book at ``price``.
    MARKET
        Marketable against the opposite book at any price (sweeps price
        levels best-first); never rests. Unfilled remainder is
        cancelled, not queued, since a market order has no price to
        rest at.
    """

    LIMIT = "LIMIT"
    MARKET = "MARKET"


class OrderStatus(Enum):
    """Terminal / in-flight status of an order after processing."""

    FILLED = "FILLED"  # fully filled, nothing resting
    PARTIALLY_FILLED = "PARTIALLY_FILLED"  # some filled, remainder resting
    RESTING = "RESTING"  # nothing filled, entire quantity resting
    CANCELLED = "CANCELLED"  # removed from book, no further fills possible
    REJECTED = "REJECTED"  # never entered the book (e.g. bad quantity)
