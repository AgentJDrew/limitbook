"""A single price level: a FIFO (time-priority) queue of resting orders.

Backed by :class:`collections.deque`, which gives O(1) append (new order
joins the back of the queue) and O(1) popleft (oldest order fills first).
Cancelling an order that is *not* at the front of the queue is the one
operation a plain deque cannot do in O(1) — see the complexity table in
the package README for the full accounting. This engine accepts O(k) worst
case for mid-queue cancel (k = orders at that price level) in exchange for
O(1) everything else, which is the right trade for typical book depth
(dozens, not millions, of orders per price level).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator

from .orders import Order
from .types import OrderId, Quantity

__all__ = ["PriceLevel"]


class PriceLevel:
    """FIFO queue of orders resting at a single price."""

    __slots__ = ("price", "_orders")

    def __init__(self, price: int) -> None:
        self.price = price
        self._orders: deque[Order] = deque()

    def add(self, order: Order) -> None:
        """Append an order to the back of the queue (joins last in time priority)."""
        self._orders.append(order)

    def peek_front(self) -> Order | None:
        """Return the oldest (next-to-fill) order without removing it."""
        return self._orders[0] if self._orders else None

    def pop_front(self) -> Order:
        """Remove and return the oldest order. Raises IndexError if empty."""
        return self._orders.popleft()

    def remove(self, order_id: OrderId) -> Order | None:
        """Remove a specific order by id, wherever it sits in the queue.

        O(k) in the number of orders at this level: a targeted cancel or
        modify does not know queue position in advance, so this scans.
        Returns the removed :class:`~limitbook.orders.Order`, or ``None``
        if no order with that id is at this level.
        """
        for i, o in enumerate(self._orders):
            if o.order_id == order_id:
                del self._orders[i]
                return o
        return None

    def total_qty(self) -> Quantity:
        """Sum of remaining quantity across every order at this level. O(k)."""
        return sum(o.remaining_qty for o in self._orders)

    def order_count(self) -> int:
        return len(self._orders)

    def is_empty(self) -> bool:
        return len(self._orders) == 0

    def __iter__(self) -> Iterator[Order]:
        """Iterate oldest-first (time priority order)."""
        return iter(self._orders)

    def __len__(self) -> int:
        return len(self._orders)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"PriceLevel(price={self.price}, orders={len(self._orders)}, qty={self.total_qty()})"
