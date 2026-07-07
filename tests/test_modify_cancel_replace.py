"""Scenario (f): modify (cancel-replace) loses time priority, even when the
price is unchanged. Documents the mechanism: modify == cancel + fresh
submit, so the resulting order gets a new id and goes to the back of the
queue at its (possibly identical) price."""

from __future__ import annotations

import pytest

from limitbook import OrderBook, OrderNotFoundError, Side


def test_modify_same_price_moves_order_to_back_of_queue() -> None:
    book = OrderBook()
    first = book.submit_limit(Side.SELL, price=100, quantity=5).order
    second = book.submit_limit(Side.SELL, price=100, quantity=5).order

    # bump `first`'s quantity but keep the same price: still loses priority
    modify_result = book.modify(first.order_id, new_price=100, new_quantity=8)

    assert book.order_at_front(Side.SELL, 100).order_id == second.order_id
    # a fill at 100 for 5 should now hit `second` first, not the modified order
    fill = book.submit_limit(Side.BUY, price=100, quantity=5)
    assert fill.trades[0].maker_order_id == second.order_id
    assert fill.trades[0].maker_order_id != modify_result.order.order_id


def test_modified_order_gets_a_new_order_id() -> None:
    book = OrderBook()
    original = book.submit_limit(Side.SELL, price=100, quantity=5).order

    result = book.modify(original.order_id, new_price=100, new_quantity=5)

    assert result.order.order_id != original.order_id
    assert book.get_order(original.order_id) is None
    assert book.get_order(result.order.order_id) is not None


def test_modify_changes_price_and_requeues_at_new_level() -> None:
    book = OrderBook()
    order = book.submit_limit(Side.SELL, price=100, quantity=5).order

    result = book.modify(order.order_id, new_price=102, new_quantity=5)

    assert book.get_order(order.order_id) is None
    assert book.best_ask() == 102
    assert result.order.price == 102


def test_modify_to_a_marketable_price_fills_immediately() -> None:
    """If the new price crosses the spread, modify's cancel-replace
    re-submission matches just like any other marketable limit order."""
    book = OrderBook()
    book.submit_limit(Side.BUY, price=100, quantity=5)
    resting_ask = book.submit_limit(Side.SELL, price=105, quantity=5).order

    result = book.modify(resting_ask.order_id, new_price=100, new_quantity=5)

    assert len(result.trades) == 1
    assert result.trades[0].price == 100
    assert result.status.name == "FILLED"


def test_modify_nonexistent_order_raises_and_does_not_create_a_phantom_order() -> None:
    book = OrderBook()
    with pytest.raises(OrderNotFoundError):
        book.modify(999, new_price=100, new_quantity=5)
    assert book.best_ask() is None
    assert book.best_bid() is None


def test_modify_preserves_side_of_the_original_order() -> None:
    book = OrderBook()
    order = book.submit_limit(Side.BUY, price=100, quantity=5).order

    result = book.modify(order.order_id, new_price=99, new_quantity=3)

    assert result.order.side is Side.BUY
    assert book.best_bid() == 99


def test_repeated_modify_keeps_losing_priority_each_time() -> None:
    book = OrderBook()
    a = book.submit_limit(Side.SELL, price=100, quantity=5).order
    b = book.submit_limit(Side.SELL, price=100, quantity=5).order

    r1 = book.modify(a.order_id, new_price=100, new_quantity=5)
    r2 = book.modify(r1.order.order_id, new_price=100, new_quantity=5)

    # after two modifies, the `a` lineage is still last in line, behind `b`
    assert book.order_at_front(Side.SELL, 100).order_id == b.order_id
    fill = book.submit_limit(Side.BUY, price=100, quantity=10)
    assert [t.maker_order_id for t in fill.trades] == [b.order_id, r2.order.order_id]
