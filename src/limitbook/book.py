"""The limit order book and matching engine.

Data structure
--------------
Each side of the book is:

* a ``dict[int, PriceLevel]`` mapping price (ticks) -> FIFO queue of orders
  resting at that price — the source of truth for "does this price level
  exist and what's in it", O(1) average lookup/insert/delete by price;
* a min-heap (``heapq``) of prices, used to find the best price on that
  side in O(log n). Bids use *negated* prices in the heap so that the
  smallest negated price is the largest real price (Python's ``heapq`` is
  min-heap only); asks push real prices directly.

The heap is **not** kept perfectly in sync with the dict. When a price
level empties out (last order cancelled or filled away), we do not
eagerly scan and remove its entry from the heap — that would cost O(n).
Instead we use **lazy deletion**: the price stays in the heap until it
bubbles to the top, at which point we check the dict; if the level no
longer exists (or is empty), we pop it and move on. This is the standard
technique for a "priority queue with deletion" and keeps every hot-path
operation at the complexity documented in the README's complexity table:
push O(log n), best-price-with-cleanup O(log n) amortized, cancel-by-id
O(k) where k = orders at that one price level (via the dict, not a heap
scan).

Determinism
-----------
Given the same sequence of ``submit`` / ``cancel`` / ``modify`` calls (and
the same starting state), an :class:`OrderBook` produces bit-identical
trades, ids, and resting state every time. There is no wall-clock,
randomness, or hashing-order dependency in the matching path: time
priority is the monotonic ``entry_seq`` counter, not ``time.time()``, and
iteration order within a price level is deque order, not dict/set order.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass

from .depth import DepthLevel, DepthSnapshot
from .exceptions import BookInvariantError, InvalidOrderError, OrderNotFoundError
from .orders import Order
from .price_level import PriceLevel
from .result import SubmitResult
from .trade import Trade
from .types import OrderId, OrderStatus, OrderType, Price, Quantity, Side

__all__ = ["OrderBook"]


@dataclass
class _Located:
    """Internal index entry: where does a live order id currently sit?"""

    side: Side
    price: Price


class OrderBook:
    """A single-symbol limit order book with strict price-time priority matching.

    Not thread-safe: this is an in-process, single-threaded matching engine
    (as real matching engines are — concurrency is handled by sequencing
    input into a single-writer queue upstream, not by locking the book).
    """

    def __init__(self) -> None:
        # price -> PriceLevel, one dict per side
        self._bids: dict[Price, PriceLevel] = {}
        self._asks: dict[Price, PriceLevel] = {}
        # heaps of *candidate* prices, lazily reconciled against the dicts above.
        # Bids store negated price (max-heap via min-heap negation trick).
        self._bid_heap: list[Price] = []
        self._ask_heap: list[Price] = []
        # order_id -> which side/price it's resting at, for O(1) cancel/modify lookup
        self._index: dict[OrderId, _Located] = {}
        self._order_seq = itertools.count(1)
        self._trade_seq = itertools.count(1)

    # ------------------------------------------------------------------
    # public API: submit / cancel / modify
    # ------------------------------------------------------------------

    def submit_limit(self, side: Side, price: Price, quantity: Quantity) -> SubmitResult:
        """Submit a LIMIT order.

        If it crosses the spread it matches immediately (best price first,
        oldest order first within a level) up to ``quantity``; any
        unfilled remainder rests on the book at ``price``. An order that
        does not cross rests in full.
        """
        self._validate(price, quantity, order_type=OrderType.LIMIT)
        order_id = next(self._order_seq)
        order = Order(
            order_id=order_id,
            side=side,
            order_type=OrderType.LIMIT,
            price=price,
            quantity=quantity,
            entry_seq=order_id,
        )
        trades = self._match(order)
        resting = False
        if order.remaining_qty > 0:
            self._rest(order)
            resting = True
        status = self._status_for(order, resting)
        return SubmitResult(order=order, trades=tuple(trades), status=status, resting=resting)

    def submit_market(self, side: Side, quantity: Quantity) -> SubmitResult:
        """Submit a MARKET order.

        Matches against the opposite side of the book at whatever prices
        are available, best price first, until ``quantity`` is filled or
        the book on that side is empty. Never rests: any unfilled
        remainder (including the entire order, if the book was empty) is
        simply not filled — there is no price to queue it at.
        """
        self._validate(price=None, quantity=quantity, order_type=OrderType.MARKET)
        order_id = next(self._order_seq)
        order = Order(
            order_id=order_id,
            side=side,
            order_type=OrderType.MARKET,
            price=None,
            quantity=quantity,
            entry_seq=order_id,
        )
        trades = self._match(order)
        status = self._status_for(order, resting=False)
        return SubmitResult(order=order, trades=tuple(trades), status=status, resting=False)

    def cancel(self, order_id: OrderId) -> Order:
        """Cancel a resting order by id.

        Removes it from its price level (and drops the empty level, if
        any) while leaving every other order at that level in its
        original relative order — cancelling order B does not touch the
        time priority of orders A (ahead of B) or C (behind B).

        Raises :class:`~limitbook.exceptions.OrderNotFoundError` if
        ``order_id`` is not currently resting (never existed, already
        filled, or already cancelled).

        The returned :class:`~limitbook.orders.Order` keeps whatever
        ``remaining_qty`` it had the instant before cancellation — that
        is the quantity being freed by this cancel, and callers (e.g. a
        quantity-conservation check) need it intact. It is *not* zeroed
        out here: zeroing it would make ``filled_qty`` read as if the
        cancelled quantity had been filled, which is wrong. The order is
        fully unlinked from the book's internal index and price level by
        this point regardless, so it can no longer be matched or
        cancelled again even though its ``remaining_qty`` field still
        shows its last true value.
        """
        located = self._index.pop(order_id, None)
        if located is None:
            raise OrderNotFoundError(f"order {order_id} is not resting on the book")
        levels = self._bids if located.side is Side.BUY else self._asks
        level = levels[located.price]
        order = level.remove(order_id)
        if order is None:
            # The id-index said order_id was resting at this price, but the
            # level itself disagrees. This is a real (always-checked, never
            # optimized-away) invariant guard, not a placeholder: it would
            # only fire on a bug in this library's own bookkeeping, never
            # on bad caller input (that's InvalidOrderError's job).
            raise BookInvariantError(
                f"order {order_id} was indexed at price {located.price} "
                f"but is not present in that price level"
            )
        if level.is_empty():
            del levels[located.price]
        return order

    def modify(self, order_id: OrderId, new_price: Price, new_quantity: Quantity) -> SubmitResult:
        """Cancel-replace: modify a resting order's price and/or quantity.

        Implemented as an atomic cancel of the old order followed by a
        fresh :meth:`submit_limit` at the new price/quantity. This is
        deliberate, not a shortcut: **any** modification — even a
        quantity-only decrease at an unchanged price — allocates a brand
        new ``order_id`` and ``entry_seq`` and moves the order to the
        back of its new price level's queue. Real exchanges implement
        modify this way specifically so that traders cannot use modify to
        cheaply "top up" a stale resting order without losing their place
        in line; only an outright cancel + fresh order (which is what
        this does) is fair to orders that were already queued behind it.
        The returned :class:`SubmitResult` reflects the new order —
        including any immediate fills if the new price is now marketable.

        Raises :class:`~limitbook.exceptions.OrderNotFoundError` if
        ``order_id`` is not currently resting.
        """
        old = self.cancel(order_id)  # raises OrderNotFoundError if absent
        return self.submit_limit(old.side, new_price, new_quantity)

    # ------------------------------------------------------------------
    # book state / market data
    # ------------------------------------------------------------------

    def best_bid(self) -> Price | None:
        """Highest resting buy price, or ``None`` if no bids. O(log n) amortized."""
        return self._best_price(self._bid_heap, self._bids, negated=True)

    def best_ask(self) -> Price | None:
        """Lowest resting sell price, or ``None`` if no asks. O(log n) amortized."""
        return self._best_price(self._ask_heap, self._asks, negated=False)

    def spread(self) -> int | None:
        """``best_ask - best_bid``, or ``None`` if either side is empty."""
        bb, ba = self.best_bid(), self.best_ask()
        return None if bb is None or ba is None else ba - bb

    def mid(self) -> float | None:
        """``(best_bid + best_ask) / 2``, or ``None`` if either side is empty."""
        bb, ba = self.best_bid(), self.best_ask()
        return None if bb is None or ba is None else (bb + ba) / 2

    def depth(self, levels: int | None = None) -> DepthSnapshot:
        """L2 snapshot of both sides, best-first, optionally truncated to ``levels`` rows."""
        bid_prices = sorted(self._bids.keys(), reverse=True)
        ask_prices = sorted(self._asks.keys())
        if levels is not None:
            bid_prices = bid_prices[:levels]
            ask_prices = ask_prices[:levels]
        bids = tuple(
            DepthLevel(p, self._bids[p].total_qty(), self._bids[p].order_count())
            for p in bid_prices
        )
        asks = tuple(
            DepthLevel(p, self._asks[p].total_qty(), self._asks[p].order_count())
            for p in ask_prices
        )
        return DepthSnapshot(bids=bids, asks=asks)

    def order_at_front(self, side: Side, price: Price) -> Order | None:
        """Peek the next order to fill at ``price`` on ``side`` (oldest / time-priority-first)."""
        levels = self._bids if side is Side.BUY else self._asks
        level = levels.get(price)
        return level.peek_front() if level is not None else None

    def get_order(self, order_id: OrderId) -> Order | None:
        """Look up a currently-resting order by id, or ``None`` if not resting."""
        located = self._index.get(order_id)
        if located is None:
            return None
        levels = self._bids if located.side is Side.BUY else self._asks
        level = levels[located.price]
        for o in level:
            if o.order_id == order_id:
                return o
        return None  # pragma: no cover - defensive; index/level invariant should prevent this

    def total_resting_qty(self) -> Quantity:
        """Sum of remaining quantity across every resting order, both sides.

        Used by the quantity-conservation invariant (see
        ``tests/test_invariants_property.py``): for any sequence of
        submissions, every unit of submitted quantity ends up in exactly
        one of {filled, resting, cancelled, unfilled MARKET remainder}.
        """
        return sum(level.total_qty() for level in self._bids.values()) + sum(
            level.total_qty() for level in self._asks.values()
        )

    def is_crossed(self) -> bool:
        """``True`` iff best_bid >= best_ask (should never happen post-match)."""
        bb, ba = self.best_bid(), self.best_ask()
        if bb is None or ba is None:
            return False
        return bb >= ba

    # ------------------------------------------------------------------
    # internals: matching
    # ------------------------------------------------------------------

    def _match(self, aggressor: Order) -> list[Trade]:
        """Match ``aggressor`` against the opposite side, best-price-first,
        oldest-order-first within a level, until it is filled or the
        opposite side has no more marketable liquidity. Mutates
        ``aggressor.remaining_qty`` and every maker order it touches in
        place. Empties out (and removes) fully-filled price levels as it
        goes.
        """
        trades: list[Trade] = []
        opposite_levels = self._asks if aggressor.side is Side.BUY else self._bids
        opposite_heap = self._ask_heap if aggressor.side is Side.BUY else self._bid_heap
        negated = aggressor.side is Side.SELL  # bid heap stores negated prices

        while aggressor.remaining_qty > 0:
            best_price = self._best_price(opposite_heap, opposite_levels, negated=negated)
            if best_price is None:
                break  # opposite side exhausted
            still_marketable = self._crosses(aggressor.side, aggressor.price, best_price)
            if aggressor.order_type is OrderType.LIMIT and not still_marketable:
                break  # best opposite price is no longer marketable against this limit

            level = opposite_levels[best_price]
            while aggressor.remaining_qty > 0 and not level.is_empty():
                maker = level.peek_front()
                if maker is None:
                    # Unreachable: the loop guard just checked not
                    # level.is_empty(). Checked explicitly (not an assert)
                    # so this can't misbehave under `python -O`, and to
                    # narrow the type for the type checker without relying
                    # on a statement that optimized builds discard.
                    raise BookInvariantError(
                        f"price level {best_price} reported non-empty but peek_front() is None"
                    )
                fill_qty = min(aggressor.remaining_qty, maker.remaining_qty)

                maker.remaining_qty -= fill_qty
                aggressor.remaining_qty -= fill_qty

                trades.append(
                    Trade(
                        trade_id=next(self._trade_seq),
                        price=best_price,  # maker-price convention, see trade.py
                        quantity=fill_qty,
                        aggressor_side=aggressor.side,
                        aggressor_order_id=aggressor.order_id,
                        maker_order_id=maker.order_id,
                    )
                )

                if maker.is_filled:
                    level.pop_front()
                    del self._index[maker.order_id]
                # else: partially filled maker stays at the front of the
                # queue (still first in time priority) and absorbs the
                # next fill too, if the aggressor has more quantity left.

            if level.is_empty():
                del opposite_levels[best_price]
                # heap entry for best_price is now stale; left for lazy
                # cleanup next time _best_price pops the heap.

        return trades

    def _crosses(
        self, aggressor_side: Side, limit_price: Price | None, opposite_price: Price
    ) -> bool:
        """Is ``opposite_price`` marketable against a LIMIT at ``limit_price``?"""
        if aggressor_side is Side.BUY:
            return limit_price is not None and limit_price >= opposite_price
        return limit_price is not None and limit_price <= opposite_price

    def _rest(self, order: Order) -> None:
        """Insert an order (or its unfilled remainder) into the book."""
        if order.price is None:
            # Structurally unreachable: only submit_limit calls _rest, and
            # only on a LIMIT order, which _validate() already required to
            # carry a positive price. Checked unconditionally (not an
            # assert) so a future internal change that violates this can't
            # silently misbehave under `python -O`.
            raise BookInvariantError("_rest() called with a MARKET (price=None) order")
        levels = self._bids if order.side is Side.BUY else self._asks
        heap = self._bid_heap if order.side is Side.BUY else self._ask_heap
        key = -order.price if order.side is Side.BUY else order.price

        level = levels.get(order.price)
        if level is None:
            level = PriceLevel(order.price)
            levels[order.price] = level
            heapq.heappush(heap, key)
        level.add(order)
        self._index[order.order_id] = _Located(side=order.side, price=order.price)

    @staticmethod
    def _best_price(
        heap: list[Price], levels: dict[Price, PriceLevel], *, negated: bool
    ) -> Price | None:
        """Return the best (top-of-book) price on one side, lazily discarding
        stale heap entries whose price level has since emptied/vanished.
        O(log n) amortized: each stale entry is pushed once and popped
        once over the life of the book, so the amortized cost per call is
        the cost of the *live* pops only.
        """
        while heap:
            candidate = heap[0]
            price = -candidate if negated else candidate
            level = levels.get(price)
            if level is not None and not level.is_empty():
                return price
            heapq.heappop(heap)  # stale: level gone or emptied since pushed
        return None

    def _status_for(self, order: Order, resting: bool) -> OrderStatus:
        """Determine the terminal status to report for a just-processed order.

        A MARKET order never rests (by definition) and its disposition is
        always terminal the instant ``_match`` returns — whether it filled
        completely, partially, or not at all (empty/one-sided book), that
        is simply ``FILLED`` (fully processed), never ``CANCELLED``:
        nothing was cancelled, there was just no liquidity to take.
        ``CANCELLED`` is reserved for :meth:`cancel` removing a *resting*
        order from the book, which this method never reports on.
        """
        if order.order_type is OrderType.MARKET:
            return OrderStatus.FILLED
        if resting:
            return OrderStatus.RESTING if order.filled_qty == 0 else OrderStatus.PARTIALLY_FILLED
        return OrderStatus.FILLED

    @staticmethod
    def _validate(price: Price | None, quantity: Quantity, *, order_type: OrderType) -> None:
        if quantity <= 0:
            raise InvalidOrderError(f"quantity must be positive, got {quantity}")
        if order_type is OrderType.LIMIT:
            if price is None or price <= 0:
                raise InvalidOrderError(f"LIMIT order requires a positive price, got {price}")
        else:  # MARKET
            if price is not None:
                raise InvalidOrderError("MARKET order must not specify a price")
