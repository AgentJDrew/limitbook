"""Order representation.

An :class:`Order` is a mutable record: ``remaining_qty`` is decremented in
place as fills occur, so the same object reference held by the book's price
level, the return value handed back to the caller, and any external
reference all observe fills consistently. Identity (``order_id``) and
``entry_seq`` (the tie-breaker for time priority) never change after
creation — a cancel-replace (MODIFY) always allocates a *new* ``Order``
with a *new* ``entry_seq``, which is precisely what "loses time priority"
means mechanically (see :meth:`limitbook.book.OrderBook.modify`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .types import OrderId, OrderType, Price, Quantity, Side

__all__ = ["Order"]


@dataclass
class Order:
    """A single order, resting or in-flight.

    Parameters
    ----------
    order_id:
        Unique, immutable identifier assigned by the book at submission.
    side:
        :class:`~limitbook.types.Side.BUY` or ``SELL``.
    order_type:
        :class:`~limitbook.types.OrderType.LIMIT` or ``MARKET``.
    price:
        Limit price in integer ticks. Required for LIMIT orders; must be
        ``None`` for MARKET orders (a market order has no price — it takes
        whatever the book offers).
    quantity:
        Original quantity requested. Never mutated after creation; use
        this to compute how much of an order has filled
        (``quantity - remaining_qty``).
    remaining_qty:
        Quantity not yet filled. Decremented as trades occur. Defaults to
        ``quantity`` at construction.
    entry_seq:
        Monotonic sequence number assigned at submission, used as the
        strict tie-breaker for time priority among orders resting at the
        same price (lower ``entry_seq`` == earlier == fills first). This
        is *not* the same as ``order_id`` in general, though this engine
        happens to allocate them from the same counter for simplicity —
        callers should not rely on that coincidence.
    """

    order_id: OrderId
    side: Side
    order_type: OrderType
    price: Price | None
    quantity: Quantity
    remaining_qty: Quantity = field(default=-1)
    entry_seq: int = 0

    def __post_init__(self) -> None:
        if self.remaining_qty == -1:
            self.remaining_qty = self.quantity

    @property
    def filled_qty(self) -> Quantity:
        """How much of this order has been filled so far."""
        return self.quantity - self.remaining_qty

    @property
    def is_filled(self) -> bool:
        return self.remaining_qty <= 0

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (
            f"Order(id={self.order_id}, {self.side.name}, {self.order_type.value}, "
            f"price={self.price}, qty={self.remaining_qty}/{self.quantity}, "
            f"seq={self.entry_seq})"
        )
