"""Scenario (h): property-style testing of the book's core integrity
invariants under long, randomized sequences of operations.

Invariants asserted after every single operation (not just at the end),
so a violation is pinpointed to the exact operation that caused it:

1. Never crossed: best_bid < best_ask whenever both sides are non-empty.
2. Quantity conservation: submitted == filled + resting + cancelled +
   unfilled_market_remainder, tracked across the whole run.

   ``filled`` is a sum of *per-order* fill amounts, not a sum of *trades*:
   one Trade of quantity Q satisfies Q units of the aggressor's own
   demand and, independently, Q units of the maker's own demand (each
   was separately "submitted" — the maker's, whenever it first rested).
   So a single trade legitimately adds Q to ``filled`` twice: once via
   the aggressor order's own ``filled_qty`` when it is submitted, once
   via that same quantity credited to the maker side when the trade is
   generated. Do not "simplify" this to one credit per trade — that
   under-counts by exactly one side's worth of every fill.

   ``unfilled_market_remainder`` is not a fudge factor either: a MARKET
   order that cannot fully fill against available liquidity does not
   rest (there is no price to queue it at, by design — see
   ``OrderBook.submit_market``) and was not cancelled either, so its
   leftover quantity is neither "resting" nor "cancelled". It is tracked
   as its own explicit, independently-verifiable bucket (exactly
   ``order.remaining_qty`` on every MARKET submission).
3. Non-negative quantities: no order's remaining_qty ever goes negative.
4. Price-time order preserved: within any price level, iterating the
   level's orders always yields non-decreasing entry_seq (never
   reordered by a fill or a partial fill).

Two complementary harnesses are used:

* A hand-rolled seeded ``random.Random`` harness (spec's explicit ask:
  "a seeded RNG") that runs a long fixed-length sequence — deterministic,
  reproducible by seed, easy to read.
* A Hypothesis ``@given`` property test that lets Hypothesis *search* for
  violating sequences and shrink any failure to a minimal repro. This is
  the stronger check: Hypothesis will happily explore sequences a
  hand-picked seed would never generate.
"""

from __future__ import annotations

import contextlib
import random

from hypothesis import given, settings
from hypothesis import strategies as st

from limitbook import Order, OrderBook, OrderNotFoundError, Side

MAX_PRICE = 110
MIN_PRICE = 90
MAX_QTY = 20


def _assert_invariants(book: OrderBook) -> None:
    bb, ba = book.best_bid(), book.best_ask()
    if bb is not None and ba is not None:
        assert bb < ba, f"crossed book: best_bid={bb} >= best_ask={ba}"

    for side in (Side.BUY, Side.SELL):
        levels = book._bids if side is Side.BUY else book._asks  # noqa: SLF001 - white-box invariant check
        for price, level in levels.items():
            seqs = [o.entry_seq for o in level]
            assert seqs == sorted(seqs), (
                f"time priority violated at price {price}: entry_seq order {seqs} is not sorted"
            )
            for o in level:
                assert o.remaining_qty >= 0, f"negative remaining_qty on order {o.order_id}"
                assert o.remaining_qty <= o.quantity, f"order {o.order_id} filled more than it had"

    assert book.total_resting_qty() >= 0


class _SeededRandomHarness:
    """Deterministic random operation-sequence harness driven by a seeded RNG."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.book = OrderBook()
        self.live_order_ids: list[int] = []
        self.submitted_total = 0
        self.filled_total = 0
        self.cancelled_total = 0
        self.unfilled_market_total = 0

    def run(self, n_ops: int) -> None:
        for _ in range(n_ops):
            self._one_op()
            _assert_invariants(self.book)
        self._assert_conservation()

    def _one_op(self) -> None:
        roll = self.rng.random()
        if roll < 0.45:
            self._submit_limit()
        elif roll < 0.65:
            self._submit_market()
        elif roll < 0.85:
            self._cancel_random()
        else:
            self._modify_random()

    def _submit_limit(self) -> None:
        side = self.rng.choice([Side.BUY, Side.SELL])
        price = self.rng.randint(MIN_PRICE, MAX_PRICE)
        qty = self.rng.randint(1, MAX_QTY)
        self.submitted_total += qty
        result = self.book.submit_limit(side, price, qty)
        self._book_aggressor_fill(result.order)
        self._book_maker_fills(result.trades)
        if result.resting:
            self.live_order_ids.append(result.order.order_id)
        self._drop_fully_filled_makers(result.trades)

    def _submit_market(self) -> None:
        side = self.rng.choice([Side.BUY, Side.SELL])
        qty = self.rng.randint(1, MAX_QTY)
        self.submitted_total += qty
        result = self.book.submit_market(side, qty)
        self._book_aggressor_fill(result.order)
        self._book_maker_fills(result.trades)
        self._drop_fully_filled_makers(result.trades)
        # a MARKET order never rests; whatever it could not fill against
        # available liquidity simply evaporates (see class docstring point 2)
        self.unfilled_market_total += result.order.remaining_qty

    def _cancel_random(self) -> None:
        if not self.live_order_ids:
            return
        idx = self.rng.randrange(len(self.live_order_ids))
        order_id = self.live_order_ids.pop(idx)
        order = self.book.get_order(order_id)
        if order is None:
            return  # got fully filled by a prior op in this same pass; not an error
        qty_left = order.remaining_qty
        self.book.cancel(order_id)
        self.cancelled_total += qty_left

    def _modify_random(self) -> None:
        if not self.live_order_ids:
            return
        idx = self.rng.randrange(len(self.live_order_ids))
        order_id = self.live_order_ids[idx]
        order = self.book.get_order(order_id)
        if order is None:
            self.live_order_ids.pop(idx)
            return
        new_price = self.rng.randint(MIN_PRICE, MAX_PRICE)
        new_qty = self.rng.randint(1, MAX_QTY)
        # modify = cancel (frees old remaining_qty) + fresh submit (new_qty is "submitted")
        self.cancelled_total += order.remaining_qty
        self.submitted_total += new_qty
        self.live_order_ids.pop(idx)
        result = self.book.modify(order_id, new_price, new_qty)
        self._book_aggressor_fill(result.order)
        self._book_maker_fills(result.trades)
        if result.resting:
            self.live_order_ids.append(result.order.order_id)
        self._drop_fully_filled_makers(result.trades)

    def _book_aggressor_fill(self, order: Order) -> None:
        """Credit the just-submitted order's own fill to filled_total.

        ``filled_total`` is a sum of *per-order* fill amounts, not a sum
        of *trades*: a single trade of quantity Q satisfies Q units of
        the aggressor's own demand AND Q units of the maker's own demand
        simultaneously. Both are real, independent quantities that were
        each separately "submitted" (once by the aggressor's order, once
        by the maker's order long ago) — so the same trade legitimately
        contributes to filled_total twice, once from each order's side.
        This call books the aggressor's half; :meth:`_book_maker_fills`
        books each touched maker's half.
        """
        self.filled_total += order.filled_qty

    def _book_maker_fills(self, trades: tuple) -> None:
        """Credit each maker order's own fill to filled_total (see
        :meth:`_book_aggressor_fill` for why this is a separate, additive
        credit and not a re-statement of the same quantity)."""
        self.filled_total += sum(t.quantity for t in trades)

    def _drop_fully_filled_makers(self, trades: tuple) -> None:
        """Housekeeping only (no quantity accounting): a maker order fully
        consumed by ``trades`` is gone from the book, so drop its id from
        ``live_order_ids`` or a later random pick would find a ghost.
        """
        for t in trades:
            maker_id = t.maker_order_id
            if maker_id in self.live_order_ids and self.book.get_order(maker_id) is None:
                self.live_order_ids.remove(maker_id)

    def _assert_conservation(self) -> None:
        resting_now = self.book.total_resting_qty()
        accounted = (
            self.filled_total
            + resting_now
            + self.cancelled_total
            + self.unfilled_market_total
        )
        assert self.submitted_total == accounted, (
            f"conservation violated: submitted={self.submitted_total} != "
            f"filled={self.filled_total} + resting={resting_now} + "
            f"cancelled={self.cancelled_total} + "
            f"unfilled_market={self.unfilled_market_total} (sum={accounted})"
        )


def test_seeded_random_sequence_holds_invariants_seed_1() -> None:
    _SeededRandomHarness(seed=1).run(n_ops=500)


def test_seeded_random_sequence_holds_invariants_seed_42() -> None:
    _SeededRandomHarness(seed=42).run(n_ops=500)


def test_seeded_random_sequence_holds_invariants_seed_20260707() -> None:
    _SeededRandomHarness(seed=20260707).run(n_ops=1000)


# ---------------------------------------------------------------------------
# Hypothesis property test: let the framework search for violating sequences
# ---------------------------------------------------------------------------

_op = st.tuples(
    st.sampled_from(["limit", "market", "cancel"]),
    st.sampled_from([Side.BUY, Side.SELL]),
    st.integers(min_value=MIN_PRICE, max_value=MAX_PRICE),
    st.integers(min_value=1, max_value=MAX_QTY),
)


@given(ops=st.lists(_op, min_size=1, max_size=200))
@settings(max_examples=200)
def test_book_never_crosses_or_goes_negative_under_arbitrary_ops(
    ops: list[tuple[str, Side, int, int]],
) -> None:
    """Hypothesis explores arbitrary (kind, side, price, qty) sequences.
    ``cancel`` picks an arbitrary integer id (usually invalid, which is
    fine and expected — an OrderNotFoundError is caught and ignored, since
    the object under test here is the *book*, not the harness's id
    tracking). No conservation accounting on this path (that's covered by
    the seeded harness above, which tracks ids precisely) — this path
    exists purely to have Hypothesis hammer on crossed-book /
    negative-quantity / priority-ordering, which it can check with zero
    bookkeeping since they're pure book-state predicates.
    """
    book = OrderBook()
    for kind, side, price, qty in ops:
        if kind == "limit":
            book.submit_limit(side, price, qty)
        elif kind == "market":
            book.submit_market(side, qty)
        else:  # cancel - id is essentially random; most attempts miss
            # reuse the price int as an arbitrary order id; OrderNotFoundError
            # is expected almost every time (most random ids aren't resting)
            with contextlib.suppress(OrderNotFoundError):
                book.cancel(price)
        _assert_invariants(book)
