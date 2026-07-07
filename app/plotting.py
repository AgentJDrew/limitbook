"""Pure data-preparation and Plotly figure-building functions for the
dashboard. Deliberately free of any ``streamlit`` import: every function
here takes plain data in (an ``OrderBook`` / ``DepthSnapshot`` / a list of
``Trade``) and returns a plain data structure or a ``plotly.graph_objects``
figure out, with no Streamlit runtime dependency. This is what makes them
testable with plain pytest (see ``tests/test_app_smoke.py``) without
needing a running Streamlit server.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from limitbook import DepthSnapshot, OrderBook, Side, Trade

BID_COLOR = "#22c55e"  # green
ASK_COLOR = "#ef4444"  # red
ACCENT_COLOR = "#2dd4bf"  # teal, matches .streamlit/config.toml primaryColor
MUTED_TEXT = "#8b949e"
GRID_COLOR = "rgba(139, 148, 158, 0.15)"

_PLOT_FONT = dict(family="Inter, sans-serif", size=12, color=MUTED_TEXT)


def _cumulative_bids(depth: DepthSnapshot) -> tuple[list[int], list[int]]:
    """Bid depth walking DOWN from the best bid: cumulative size at or
    better than each price. Returns (prices, cumulative_qty), best-first.
    """
    prices: list[int] = []
    cumulative: list[int] = []
    running = 0
    for level in depth.bids:
        running += level.quantity
        prices.append(level.price)
        cumulative.append(running)
    return prices, cumulative


def _cumulative_asks(depth: DepthSnapshot) -> tuple[list[int], list[int]]:
    """Ask depth walking UP from the best ask: cumulative size at or
    better than each price. Returns (prices, cumulative_qty), best-first.
    """
    prices: list[int] = []
    cumulative: list[int] = []
    running = 0
    for level in depth.asks:
        running += level.quantity
        prices.append(level.price)
        cumulative.append(running)
    return prices, cumulative


def build_depth_figure(depth: DepthSnapshot, levels: int = 15) -> go.Figure:
    """Classic L2 cumulative depth chart: a stepped area of cumulative
    resting size, green bids stepping DOWN in price away from the mid,
    red asks stepping UP in price away from the mid. A dashed vertical
    line marks the mid-price when both sides are present.

    Truncated to ``levels`` price levels per side (matching the ladder's
    default) so the chart stays readable on a deep book.
    """
    fig = go.Figure()

    bid_prices, bid_cum = _cumulative_bids(depth)
    ask_prices, ask_cum = _cumulative_asks(depth)
    bid_prices, bid_cum = bid_prices[:levels], bid_cum[:levels]
    ask_prices, ask_cum = ask_prices[:levels], ask_cum[:levels]

    if bid_prices:
        # Reverse so the step trace is drawn left-to-right (low -> high price)
        # with the cumulative size stepping UP as price approaches the mid
        # from below — the classic "left wall" shape of a depth chart.
        rev_prices = list(reversed(bid_prices))
        rev_cum = list(reversed(bid_cum))
        fig.add_trace(
            go.Scatter(
                x=rev_prices,
                y=rev_cum,
                mode="lines",
                line=dict(shape="hv", color=BID_COLOR, width=1.5),
                fill="tozeroy",
                fillcolor="rgba(34, 197, 94, 0.15)",
                name="Bids",
                hovertemplate="price %{x}<br>cumulative size %{y}<extra>bid</extra>",
            )
        )

    if ask_prices:
        fig.add_trace(
            go.Scatter(
                x=ask_prices,
                y=ask_cum,
                mode="lines",
                line=dict(shape="hv", color=ASK_COLOR, width=1.5),
                fill="tozeroy",
                fillcolor="rgba(239, 68, 68, 0.15)",
                name="Asks",
                hovertemplate="price %{x}<br>cumulative size %{y}<extra>ask</extra>",
            )
        )

    if depth.mid is not None:
        # Teal accent (matches .streamlit/config.toml primaryColor) so the
        # single most important reference point on the chart — the mid —
        # stands out from the muted grid/label grey used everywhere else.
        fig.add_vline(
            x=depth.mid,
            line_dash="dash",
            line_color=ACCENT_COLOR,
            line_width=1,
            annotation_text="mid",
            annotation_font=dict(color=ACCENT_COLOR, size=10),
        )

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=_PLOT_FONT,
        showlegend=False,
        margin=dict(l=10, r=10, t=10, b=10),
        height=340,
        xaxis=dict(
            title="Price",
            gridcolor=GRID_COLOR,
            zeroline=False,
            showline=False,
        ),
        yaxis=dict(
            title="Cumulative size",
            gridcolor=GRID_COLOR,
            zeroline=False,
            showline=False,
        ),
        hovermode="x unified",
    )
    return fig


def ladder_rows(depth: DepthSnapshot, levels: int = 10) -> pd.DataFrame:
    """Book-ladder rows: top ``levels`` price levels on each side, aligned
    into a single DataFrame with bid columns on the left and ask columns
    on the right (the classic side-by-side ladder layout), best price
    closest to the middle of the table.
    """
    bids = depth.bids[:levels]
    asks = depth.asks[:levels]
    n = max(len(bids), len(asks))  # 0 when both sides are empty -> empty DataFrame, not a None row

    rows = []
    for i in range(n):
        bid = bids[i] if i < len(bids) else None
        ask = asks[i] if i < len(asks) else None
        rows.append(
            {
                "Bid size": bid.quantity if bid else None,
                "Bid orders": bid.order_count if bid else None,
                "Bid price": bid.price if bid else None,
                "Ask price": ask.price if ask else None,
                "Ask orders": ask.order_count if ask else None,
                "Ask size": ask.quantity if ask else None,
            }
        )
    return pd.DataFrame(rows)


def trade_tape_rows(trades: list[Trade], max_rows: int = 20) -> pd.DataFrame:
    """Most-recent-first table of trades for the trade-tape panel.

    ``trades`` is expected oldest-first (as accumulated across
    submissions); this reverses to show the newest print at the top,
    which is the conventional trade-tape reading order.
    """
    recent = list(reversed(trades[-max_rows:]))
    rows = [
        {
            "Trade #": t.trade_id,
            "Price": t.price,
            "Size": t.quantity,
            "Aggressor": t.aggressor_side.name,
            "Taker order": t.aggressor_order_id,
            "Maker order": t.maker_order_id,
        }
        for t in recent
    ]
    return pd.DataFrame(rows)


def seed_demo_book(book: OrderBook) -> None:
    """Populate ``book`` with a realistic-looking two-sided book for the
    "seeded demo" button: several price levels per side, multiple orders
    at some levels (to show queueing in the ladder/depth chart), roughly
    symmetric around a mid of 100.00 (in ticks: 10000, i.e. 2 decimal
    places at tick size 0.01 — see module docstring in ``limitbook.types``
    for why prices are integer ticks).

    Deterministic: always produces the same book (no randomness), so the
    "Seed demo book" button gives a reproducible starting point.
    """
    # Bids: five price levels below 10000, some with 2 stacked orders.
    book.submit_limit(Side.BUY, price=9999, quantity=12)
    book.submit_limit(Side.BUY, price=9999, quantity=8)
    book.submit_limit(Side.BUY, price=9998, quantity=25)
    book.submit_limit(Side.BUY, price=9997, quantity=6)
    book.submit_limit(Side.BUY, price=9996, quantity=40)
    book.submit_limit(Side.BUY, price=9996, quantity=15)
    book.submit_limit(Side.BUY, price=9995, quantity=18)

    # Asks: five price levels above 10001, mirrored shape.
    book.submit_limit(Side.SELL, price=10001, quantity=10)
    book.submit_limit(Side.SELL, price=10001, quantity=9)
    book.submit_limit(Side.SELL, price=10002, quantity=22)
    book.submit_limit(Side.SELL, price=10003, quantity=7)
    book.submit_limit(Side.SELL, price=10004, quantity=35)
    book.submit_limit(Side.SELL, price=10004, quantity=11)
    book.submit_limit(Side.SELL, price=10005, quantity=20)
