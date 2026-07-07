"""Scenario (e): cancel removes exactly the targeted order and preserves
every other resting order's priority and quantity."""

from __future__ import annotations

import pytest

from limitbook import OrderBook, OrderNotFoundError, Side


def test_cancel_removes_the_order_from_the_book() -> None:
    book = OrderBook()
    result = book.submit_limit(Side.SELL, price=100, quantity=5)
    order_id = result.order.order_id

    cancelled = book.cancel(order_id)

    assert cancelled.order_id == order_id
    assert cancelled.remaining_qty == 5  # nothing had filled; all 5 were freed by the cancel
    assert cancelled.filled_qty == 0
    assert book.get_order(order_id) is None
    assert book.best_ask() is None  # level is now empty and removed


def test_cancel_one_of_several_orders_leaves_the_rest_untouched() -> None:
    book = OrderBook()
    a = book.submit_limit(Side.SELL, price=100, quantity=5).order
    b = book.submit_limit(Side.SELL, price=100, quantity=7).order
    c = book.submit_limit(Side.SELL, price=101, quantity=3).order

    book.cancel(b.order_id)

    assert book.get_order(a.order_id) is not None
    assert book.get_order(b.order_id) is None
    assert book.get_order(c.order_id) is not None
    assert book.depth().asks[0].quantity == 5  # only `a` left at 100
    assert book.depth().asks[0].order_count == 1


def test_cancel_preserves_time_priority_of_remaining_orders() -> None:
    book = OrderBook()
    a = book.submit_limit(Side.SELL, price=100, quantity=5).order
    b = book.submit_limit(Side.SELL, price=100, quantity=5).order
    c = book.submit_limit(Side.SELL, price=100, quantity=5).order

    book.cancel(a.order_id)  # remove the front order

    # b should now be at the front, still ahead of c
    assert book.order_at_front(Side.SELL, 100).order_id == b.order_id
    result = book.submit_limit(Side.BUY, price=100, quantity=5)
    assert result.trades[0].maker_order_id == b.order_id
    # c is untouched: still resting, still behind whatever is at the front
    still_c = book.get_order(c.order_id)
    assert still_c is not None
    assert still_c.remaining_qty == 5


def test_cancel_nonexistent_order_raises() -> None:
    book = OrderBook()
    with pytest.raises(OrderNotFoundError):
        book.cancel(999)


def test_cancel_already_filled_order_raises() -> None:
    book = OrderBook()
    result = book.submit_limit(Side.SELL, price=100, quantity=5)
    book.submit_limit(Side.BUY, price=100, quantity=5)  # fully fills it

    with pytest.raises(OrderNotFoundError):
        book.cancel(result.order.order_id)


def test_cancel_already_cancelled_order_raises() -> None:
    book = OrderBook()
    result = book.submit_limit(Side.SELL, price=100, quantity=5)
    book.cancel(result.order.order_id)

    with pytest.raises(OrderNotFoundError):
        book.cancel(result.order.order_id)


def test_cancel_partially_filled_order_removes_only_the_remainder() -> None:
    book = OrderBook()
    result = book.submit_limit(Side.SELL, price=100, quantity=10)
    book.submit_limit(Side.BUY, price=100, quantity=4)  # partial fill, 6 left resting

    cancelled = book.cancel(result.order.order_id)

    assert cancelled.filled_qty == 4
    assert cancelled.remaining_qty == 6  # the 6 that were still resting are what cancel frees
    assert book.best_ask() is None
