"""Scenario (g): a market order against an empty book is handled gracefully
(no crash, no phantom trades), plus input validation edge cases."""

from __future__ import annotations

import pytest

from limitbook import InvalidOrderError, OrderBook, OrderStatus, Side


def test_market_order_against_completely_empty_book() -> None:
    book = OrderBook()

    result = book.submit_market(Side.BUY, quantity=10)

    assert result.trades == ()
    assert result.order.remaining_qty == 10
    assert result.order.filled_qty == 0
    assert result.resting is False
    assert result.status is OrderStatus.FILLED  # terminal: nothing to do, no rest possible
    assert book.total_resting_qty() == 0


def test_market_sell_against_empty_bid_side_only() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=5)  # asks exist, bids don't

    result = book.submit_market(Side.SELL, quantity=10)

    assert result.trades == ()
    assert book.best_ask() == 100  # untouched


def test_limit_order_against_empty_book_simply_rests() -> None:
    book = OrderBook()

    result = book.submit_limit(Side.BUY, price=100, quantity=10)

    assert result.trades == ()
    assert result.resting is True
    assert book.best_bid() == 100


def test_depth_snapshot_of_empty_book() -> None:
    book = OrderBook()
    snap = book.depth()

    assert snap.bids == ()
    assert snap.asks == ()
    assert snap.best_bid is None
    assert snap.best_ask is None
    assert snap.spread is None
    assert snap.mid is None


@pytest.mark.parametrize("quantity", [0, -1, -100])
def test_non_positive_quantity_rejected_on_limit(quantity: int) -> None:
    book = OrderBook()
    with pytest.raises(InvalidOrderError):
        book.submit_limit(Side.BUY, price=100, quantity=quantity)


@pytest.mark.parametrize("quantity", [0, -5])
def test_non_positive_quantity_rejected_on_market(quantity: int) -> None:
    book = OrderBook()
    with pytest.raises(InvalidOrderError):
        book.submit_market(Side.BUY, quantity=quantity)


@pytest.mark.parametrize("price", [0, -1, -50])
def test_non_positive_price_rejected_on_limit(price: int) -> None:
    book = OrderBook()
    with pytest.raises(InvalidOrderError):
        book.submit_limit(Side.BUY, price=price, quantity=10)


def test_rejected_order_never_touches_book_state() -> None:
    book = OrderBook()
    book.submit_limit(Side.BUY, price=100, quantity=5)  # legit resting order

    with pytest.raises(InvalidOrderError):
        book.submit_limit(Side.BUY, price=100, quantity=-1)

    # book state unaffected by the rejected submission
    assert book.best_bid() == 100
    assert book.total_resting_qty() == 5
