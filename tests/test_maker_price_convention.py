"""Scenario (d): every trade prints at the resting (maker/passive) order's
price, never the aggressor's price — including on multi-level sweeps where
the aggressor's own price (if any) differs from every fill price."""

from __future__ import annotations

from limitbook import OrderBook, Side


def test_trade_prices_at_maker_price_not_aggressor_limit_price() -> None:
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=10)  # maker asks 100

    # aggressor is willing to pay up to 105, but should only pay 100
    result = book.submit_limit(Side.BUY, price=105, quantity=10)

    assert result.trades[0].price == 100
    assert result.trades[0].price != 105


def test_maker_price_holds_symmetrically_for_sell_aggressor() -> None:
    book = OrderBook()
    book.submit_limit(Side.BUY, price=100, quantity=10)  # maker bids 100

    # aggressor would accept as low as 90, but should receive 100
    result = book.submit_limit(Side.SELL, price=90, quantity=10)

    assert result.trades[0].price == 100
    assert result.trades[0].price != 90


def test_market_order_has_no_price_but_trades_still_print_at_maker_price() -> None:
    """A MARKET order has price=None; every trade it generates must still
    carry a real maker price, proving the price comes from the resting
    side, not from the aggressor's (nonexistent) price."""
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=5)
    book.submit_limit(Side.SELL, price=101, quantity=5)

    result = book.submit_market(Side.BUY, quantity=10)

    assert result.order.price is None
    assert {t.price for t in result.trades} == {100, 101}


def test_sweep_generates_distinct_trade_prices_per_level_not_one_blended_price() -> None:
    """Regression guard against a common bug: pricing every fill in a sweep
    at the *first* touched level's price instead of each level's own price."""
    book = OrderBook()
    book.submit_limit(Side.SELL, price=100, quantity=1)
    book.submit_limit(Side.SELL, price=101, quantity=1)
    book.submit_limit(Side.SELL, price=102, quantity=1)

    result = book.submit_market(Side.BUY, quantity=3)

    prices = [t.price for t in result.trades]
    assert prices == [100, 101, 102]
    assert len(set(prices)) == 3  # not all blended to one price


def test_aggressor_and_maker_side_are_recorded_correctly() -> None:
    book = OrderBook()
    maker_result = book.submit_limit(Side.SELL, price=100, quantity=5)
    maker_id = maker_result.order.order_id

    result = book.submit_limit(Side.BUY, price=100, quantity=5)

    trade = result.trades[0]
    assert trade.aggressor_side is Side.BUY
    assert trade.maker_side is Side.SELL
    assert trade.aggressor_order_id == result.order.order_id
    assert trade.maker_order_id == maker_id
