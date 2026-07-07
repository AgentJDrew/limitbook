"""Scenario (b): two resting orders at the same price fill oldest-first
(strict FIFO time priority within a price level)."""

from __future__ import annotations

from limitbook import OrderBook, Side


def test_two_resting_orders_same_price_fill_oldest_first() -> None:
    book = OrderBook()
    first = book.submit_limit(Side.SELL, price=100, quantity=5)
    second = book.submit_limit(Side.SELL, price=100, quantity=5)

    result = book.submit_limit(Side.BUY, price=100, quantity=5)

    assert len(result.trades) == 1
    assert result.trades[0].maker_order_id == first.order.order_id
    assert result.trades[0].maker_order_id != second.order.order_id
    # the first order is now fully filled and gone; the second is untouched
    assert book.get_order(first.order.order_id) is None
    remaining = book.get_order(second.order.order_id)
    assert remaining is not None
    assert remaining.remaining_qty == 5


def test_three_resting_orders_fill_in_strict_arrival_order() -> None:
    book = OrderBook()
    o1 = book.submit_limit(Side.SELL, price=100, quantity=3).order
    o2 = book.submit_limit(Side.SELL, price=100, quantity=3).order
    o3 = book.submit_limit(Side.SELL, price=100, quantity=3).order

    result = book.submit_limit(Side.BUY, price=100, quantity=7)  # spans all 3

    maker_ids_in_order = [t.maker_order_id for t in result.trades]
    assert maker_ids_in_order == [o1.order_id, o2.order_id, o3.order_id]
    assert [t.quantity for t in result.trades] == [3, 3, 1]
    # o3 has 2 left resting, and it's still the ONLY thing at this price
    assert book.order_at_front(Side.SELL, 100).order_id == o3.order_id
    assert book.order_at_front(Side.SELL, 100).remaining_qty == 2


def test_partial_fill_of_front_order_leaves_it_still_at_the_front() -> None:
    """If the front order is only partially filled, it keeps its place at
    the front of the queue (still first in time priority) rather than
    being demoted behind the order that arrived after it."""
    book = OrderBook()
    front = book.submit_limit(Side.SELL, price=100, quantity=10).order
    back = book.submit_limit(Side.SELL, price=100, quantity=10).order

    book.submit_limit(Side.BUY, price=100, quantity=3)  # only eats into `front`

    assert book.order_at_front(Side.SELL, 100).order_id == front.order_id
    assert book.order_at_front(Side.SELL, 100).remaining_qty == 7
    still_back = book.get_order(back.order_id)
    assert still_back is not None
    assert still_back.remaining_qty == 10


def test_cancelling_middle_order_preserves_others_relative_priority() -> None:
    """This is also exercised in test_cancel.py; included here because it's
    fundamentally a time-priority-preservation property."""
    book = OrderBook()
    o1 = book.submit_limit(Side.SELL, price=100, quantity=5).order
    o2 = book.submit_limit(Side.SELL, price=100, quantity=5).order
    o3 = book.submit_limit(Side.SELL, price=100, quantity=5).order

    book.cancel(o2.order_id)

    result = book.submit_limit(Side.BUY, price=100, quantity=10)  # fills o1 then o3
    assert [t.maker_order_id for t in result.trades] == [o1.order_id, o3.order_id]
