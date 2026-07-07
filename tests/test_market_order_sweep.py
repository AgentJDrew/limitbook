"""Scenario (c): a market order sweeps multiple price levels with correct
partial fills, best price first."""

from __future__ import annotations

from limitbook import OrderBook, OrderStatus, Side


def test_market_buy_sweeps_two_ask_levels_best_price_first() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=5)
    book.submit_limit(Side.SELL, price=101, quantity=5)

    result = book.submit_market(Side.BUY, quantity=8)

    assert len(result.trades) == 2
    assert result.trades[0].price == 100  # cheapest ask consumed first
    assert result.trades[0].quantity == 5
    assert result.trades[1].price == 101
    assert result.trades[1].quantity == 3
    assert result.status is OrderStatus.FILLED
    assert result.resting is False
    assert book.best_ask() == 101  # 2 left at 101
    assert book.depth().asks[0].quantity == 2


def test_market_sell_sweeps_bids_best_price_first_ie_highest_bid_first() -> None:
    book = OrderBook()
    book.submit_limit(Side.BUY, price=99, quantity=5)
    book.submit_limit(Side.BUY, price=100, quantity=5)  # better bid, higher price

    result = book.submit_market(Side.SELL, quantity=8)

    assert result.trades[0].price == 100  # best (highest) bid first
    assert result.trades[0].quantity == 5
    assert result.trades[1].price == 99
    assert result.trades[1].quantity == 3


def test_market_order_sweeps_three_levels_with_partial_fill_on_the_last() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=2)
    book.submit_limit(Side.SELL, price=101, quantity=2)
    book.submit_limit(Side.SELL, price=102, quantity=10)

    result = book.submit_market(Side.BUY, quantity=7)

    assert [t.price for t in result.trades] == [100, 101, 102]
    assert [t.quantity for t in result.trades] == [2, 2, 3]
    assert result.order.remaining_qty == 0
    assert book.best_ask() == 102
    assert book.depth().asks[0].quantity == 7  # 10 - 3


def test_market_order_partially_fills_when_book_has_less_than_requested() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=3)

    result = book.submit_market(Side.BUY, quantity=10)

    assert len(result.trades) == 1
    assert result.trades[0].quantity == 3
    assert result.order.remaining_qty == 7
    assert result.order.filled_qty == 3
    assert result.status is OrderStatus.FILLED  # MARKET never rests: filled is terminal
    assert result.resting is False
    assert book.best_ask() is None


def test_market_order_consumes_multiple_orders_within_one_level_then_moves_on() -> None:
    book = OrderBook()
    a = book.submit_limit(Side.SELL, price=100, quantity=2).order
    b = book.submit_limit(Side.SELL, price=100, quantity=2).order
    c = book.submit_limit(Side.SELL, price=101, quantity=5).order

    result = book.submit_market(Side.BUY, quantity=5)

    # fills a (2), b (2), then 1 from the 101 level (c, partially)
    assert [t.maker_order_id for t in result.trades] == [a.order_id, b.order_id, c.order_id]
    assert [t.price for t in result.trades] == [100, 100, 101]
    assert [t.quantity for t in result.trades] == [2, 2, 1]
