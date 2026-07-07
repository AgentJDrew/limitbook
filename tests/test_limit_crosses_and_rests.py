"""Scenario (a): a limit order that crosses the spread matches, and any
unfilled residual rests on the book at its own limit price."""

from __future__ import annotations

from limitbook import OrderBook, OrderStatus, Side


def test_crossing_limit_fully_fills_against_one_resting_order() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=101, quantity=10)

    result = book.submit_limit(Side.BUY, price=101, quantity=10)

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.price == 101
    assert trade.quantity == 10
    assert result.status is OrderStatus.FILLED
    assert result.resting is False
    assert result.order.remaining_qty == 0
    assert book.best_ask() is None  # ask level fully consumed
    assert book.best_bid() is None  # nothing left to rest


def test_crossing_limit_partially_fills_and_residual_rests() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=101, quantity=4)

    result = book.submit_limit(Side.BUY, price=101, quantity=10)

    assert len(result.trades) == 1
    assert result.trades[0].quantity == 4
    assert result.status is OrderStatus.PARTIALLY_FILLED
    assert result.resting is True
    assert result.order.remaining_qty == 6
    assert book.best_bid() == 101
    assert book.best_ask() is None


def test_limit_that_does_not_cross_rests_in_full_with_no_trades() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=105, quantity=10)

    result = book.submit_limit(Side.BUY, price=101, quantity=10)  # below the ask

    assert result.trades == ()
    assert result.status is OrderStatus.RESTING
    assert result.resting is True
    assert result.order.remaining_qty == 10
    assert book.best_bid() == 101
    assert book.best_ask() == 105
    assert not book.is_crossed()


def test_limit_buy_priced_exactly_at_the_ask_crosses() -> None:
    """A BUY limit priced exactly equal to the resting ask price is marketable
    (>= comparison), not merely a price improvement away from crossing."""
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=5)

    result = book.submit_limit(Side.BUY, price=100, quantity=5)

    assert len(result.trades) == 1
    assert result.trades[0].price == 100
    assert result.status is OrderStatus.FILLED


def test_limit_sell_priced_exactly_at_the_bid_crosses() -> None:
    book = OrderBook()
    book.submit_limit(Side.BUY, price=100, quantity=5)

    result = book.submit_limit(Side.SELL, price=100, quantity=5)

    assert len(result.trades) == 1
    assert result.trades[0].price == 100
    assert result.status is OrderStatus.FILLED
