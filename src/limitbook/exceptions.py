"""Exceptions raised by the matching engine."""

from __future__ import annotations

__all__ = [
    "LimitBookError",
    "InvalidOrderError",
    "OrderNotFoundError",
    "BookInvariantError",
]


class LimitBookError(Exception):
    """Base class for all errors raised by this package."""


class InvalidOrderError(LimitBookError):
    """Raised when an order's parameters are structurally invalid.

    Examples: non-positive quantity, non-positive price on a LIMIT order,
    an explicit price supplied on a MARKET order.
    """


class OrderNotFoundError(LimitBookError):
    """Raised by :meth:`~limitbook.book.OrderBook.cancel` /
    :meth:`~limitbook.book.OrderBook.modify` when the referenced order id
    does not exist on the book (already filled, already cancelled, or
    never existed).
    """


class BookInvariantError(LimitBookError):
    """Raised if the engine detects its own internal bookkeeping has
    become inconsistent (e.g. the order-id index disagrees with a price
    level's contents). This should be unreachable in normal operation —
    seeing it means a bug in this library, not bad caller input. Unlike a
    bare ``assert``, this check is never stripped by ``python -O``, which
    matters for a library that may be embedded in someone else's
    optimized build.
    """
