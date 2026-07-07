"""limitbook dashboard — a Streamlit + Plotly visualization of the
price-time-priority matching engine.

This is an OPTIONAL layer on top of the core ``limitbook`` package (which
stays zero-dependency / stdlib-only). Run it with:

    streamlit run app/dashboard.py

All Streamlit widgets and session-state wiring live in this file; the
pure data-prep / figure-building logic (which has no ``streamlit``
import and is unit-tested directly) lives in ``app/plotting.py``.
"""

from __future__ import annotations

import streamlit as st
from plotting import build_depth_figure, ladder_rows, seed_demo_book, trade_tape_rows

from limitbook import InvalidOrderError, OrderBook, OrderType, Side

st.set_page_config(
    page_title="limitbook — LOB matching engine",
    page_icon="\U0001f4d8",
    layout="wide",
)


def _init_state() -> None:
    """Persist the OrderBook (and the running trade log) across Streamlit
    reruns via ``st.session_state`` — without this, a fresh OrderBook
    would be created on every widget interaction and all resting orders
    would be lost.
    """
    if "book" not in st.session_state:
        st.session_state.book = OrderBook()
    if "all_trades" not in st.session_state:
        st.session_state.all_trades = []
    if "last_message" not in st.session_state:
        st.session_state.last_message = None


def _submit_order(side: Side, order_type: OrderType, price: int | None, quantity: int) -> None:
    book: OrderBook = st.session_state.book
    try:
        if order_type is OrderType.LIMIT:
            if price is None:
                # render_sidebar() always supplies a price for LIMIT orders;
                # this is a checked guard (not a bare assert, which `python
                # -O` strips) against that contract being violated by a
                # future UI change, not a case reachable today.
                raise ValueError("LIMIT order submitted without a price")
            result = book.submit_limit(side, price, quantity)
        else:
            result = book.submit_market(side, quantity)
    except InvalidOrderError as exc:
        st.session_state.last_message = ("error", str(exc))
        return

    st.session_state.all_trades.extend(result.trades)
    n_trades = len(result.trades)
    fill_note = f"{n_trades} trade{'s' if n_trades != 1 else ''}" if n_trades else "no trades"
    rest_note = " (resting)" if result.resting else ""
    st.session_state.last_message = (
        "success",
        f"Order #{result.order.order_id} — {result.status.value}: {fill_note}{rest_note}",
    )


def _reset_book() -> None:
    st.session_state.book = OrderBook()
    st.session_state.all_trades = []
    st.session_state.last_message = ("info", "Book reset.")


def _seed_book() -> None:
    st.session_state.book = OrderBook()
    st.session_state.all_trades = []
    seed_demo_book(st.session_state.book)
    st.session_state.last_message = ("info", "Seeded a realistic demo book.")


def render_sidebar() -> None:
    with st.sidebar:
        st.markdown("## Submit an order")

        side_label = st.radio("Side", ["Buy", "Sell"], horizontal=True)
        side = Side.BUY if side_label == "Buy" else Side.SELL

        type_label = st.radio("Type", ["Limit", "Market"], horizontal=True)
        order_type = OrderType.LIMIT if type_label == "Limit" else OrderType.MARKET

        price = None
        if order_type is OrderType.LIMIT:
            price = st.number_input("Price (ticks)", min_value=1, value=10000, step=1)
        else:
            st.caption("Market orders take the best available price(s); no price input needed.")

        quantity = st.number_input("Quantity", min_value=1, value=10, step=1)

        if st.button("Submit order", type="primary", width="stretch"):
            price_ticks = int(price) if price is not None else None
            _submit_order(side, order_type, price_ticks, int(quantity))

        st.divider()
        st.markdown("## Book controls")
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Seed demo book", width="stretch"):
                _seed_book()
        with col_b:
            if st.button("Reset book", width="stretch"):
                _reset_book()

        if st.session_state.last_message is not None:
            kind, msg = st.session_state.last_message
            getattr(st, kind)(msg)

        st.divider()
        st.caption(
            "limitbook is a zero-dependency, stdlib-only matching engine. "
            "This dashboard is an optional visualization layer — "
            "[source](https://github.com/AgentJDrew/limitbook)."
        )


def render_metrics(book: OrderBook) -> None:
    col1, col2, col3, col4 = st.columns(4)
    best_bid = book.best_bid()
    best_ask = book.best_ask()
    spread = book.spread()
    mid = book.mid()

    col1.metric("Best bid", f"{best_bid}" if best_bid is not None else "—")
    col2.metric("Best ask", f"{best_ask}" if best_ask is not None else "—")
    col3.metric("Spread", f"{spread}" if spread is not None else "—")
    col4.metric("Mid", f"{mid:.2f}" if mid is not None else "—")


def render_body(book: OrderBook) -> None:
    depth = book.depth(levels=15)

    chart_col, ladder_col = st.columns([3, 2], gap="large")

    with chart_col:
        st.markdown("#### L2 depth")
        if depth.bids or depth.asks:
            fig = build_depth_figure(depth, levels=15)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        else:
            st.info("Book is empty — submit an order or seed the demo book.")

    with ladder_col:
        st.markdown("#### Book ladder (top 10)")
        ladder_df = ladder_rows(depth, levels=10)
        if ladder_df.empty:
            st.info("No resting orders yet.")
        else:
            st.dataframe(
                ladder_df.style.map(
                    lambda _: "color: #22c55e", subset=["Bid size", "Bid orders", "Bid price"]
                ).map(lambda _: "color: #ef4444", subset=["Ask price", "Ask orders", "Ask size"]),
                width="stretch",
                hide_index=True,
                height=380,
            )

    st.markdown("#### Trade tape")
    trades = st.session_state.all_trades
    if not trades:
        st.info("No trades yet — submit a crossing limit order or a market order.")
    else:
        st.dataframe(
            trade_tape_rows(trades, max_rows=25),
            width="stretch",
            hide_index=True,
            height=280,
        )


def main() -> None:
    _init_state()
    # Sidebar first: it's what processes button clicks / order submissions
    # (_submit_order, _seed_book, _reset_book all mutate
    # st.session_state.book). Streamlit reruns this whole script top to
    # bottom on every interaction, so any widget below this point must
    # come AFTER the sidebar runs, or it renders the PRE-click book state
    # for one rerun (e.g. metrics still showing "—" right after "Seed
    # demo book" is clicked, because they'd have read the book before the
    # seed happened).
    render_sidebar()

    st.title("limitbook")
    st.caption(
        "A zero-dependency limit-order-book matching engine with strict price-time priority. "
        "Submit orders from the sidebar and watch the book update."
    )
    st.divider()
    render_metrics(st.session_state.book)
    st.divider()
    render_body(st.session_state.book)


main()
