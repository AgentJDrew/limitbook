"""Smoke tests for the optional Streamlit + Plotly dashboard (``app/``).

These do NOT start a real Streamlit server (that needs `streamlit run`
and a browser) — they verify the things that would otherwise only be
caught at "click around in the browser and hope" time:

1. ``app/plotting.py`` (the pure, streamlit-free data-prep / figure
   layer) imports cleanly and builds a valid Plotly figure + DataFrames
   for an empty book, a seeded demo book, and a book after a few order
   submissions, without raising.
2. ``app/dashboard.py`` (the Streamlit page itself) imports cleanly.
   Streamlit page scripts execute top-level code on import (including a
   ``st.set_page_config()`` call and a trailing ``main()`` call), so a
   successful import already exercises real code paths; ``streamlit``
   ships a testing shim (``streamlit.testing.v1.AppTest``) that runs a
   script in a simulated session and is used here to go a step further
   and simulate actual sidebar interaction (submitting an order) end to
   end, without a browser.

These tests are skipped (not failed) if ``streamlit``/``plotly`` are not
installed, since the dashboard is an optional extra (``pip install
"limitbook[app]"``) and core-only environments should not be required to
have them.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
pytest.importorskip("plotly")

APP_DIR = Path(__file__).resolve().parent.parent / "app"


@pytest.fixture(autouse=True)
def _app_on_path():
    """`app/plotting.py` and `app/dashboard.py` use bare same-directory
    imports (`from plotting import ...`), which is exactly what Streamlit
    itself sets up via `_fix_sys_path` when you run `streamlit run
    app/dashboard.py`. Outside that runner (i.e. under plain pytest) we
    replicate the same effect explicitly so the import resolves the same
    way in both contexts.
    """
    sys.path.insert(0, str(APP_DIR))
    yield
    sys.path.remove(str(APP_DIR))
    # drop any modules imported under the temporary path so later tests
    # (or re-imports within this file) don't see a stale cached module
    for mod_name in ("plotting", "dashboard"):
        sys.modules.pop(mod_name, None)


def test_plotting_module_imports_cleanly() -> None:
    import plotting  # noqa: F401


def test_build_depth_figure_on_empty_book() -> None:
    from plotting import build_depth_figure

    from limitbook import OrderBook

    book = OrderBook()
    fig = build_depth_figure(book.depth(levels=15))
    assert fig.data == ()  # no bid/ask traces added when both sides are empty


def test_build_depth_figure_on_seeded_book() -> None:
    from plotting import build_depth_figure, seed_demo_book

    from limitbook import OrderBook

    book = OrderBook()
    seed_demo_book(book)
    fig = build_depth_figure(book.depth(levels=15))
    assert len(fig.data) == 2  # one bid trace, one ask trace
    trace_names = {t.name for t in fig.data}
    assert trace_names == {"Bids", "Asks"}


def test_build_depth_figure_one_sided_book_does_not_raise() -> None:
    """Regression guard: a one-sided book (only bids, or only asks) must
    still produce a valid figure, not raise on the missing side."""
    from plotting import build_depth_figure

    from limitbook import OrderBook, Side

    book = OrderBook()
    book.submit_limit(Side.BUY, price=100, quantity=10)
    fig = build_depth_figure(book.depth(levels=15))
    assert len(fig.data) == 1
    assert fig.data[0].name == "Bids"


def test_ladder_rows_shape_and_empty_case() -> None:
    from plotting import ladder_rows, seed_demo_book

    from limitbook import OrderBook

    empty_book = OrderBook()
    empty_ladder = ladder_rows(empty_book.depth(levels=10))
    assert empty_ladder.empty

    book = OrderBook()
    seed_demo_book(book)
    ladder = ladder_rows(book.depth(levels=10), levels=10)
    assert not ladder.empty
    assert list(ladder.columns) == [
        "Bid size",
        "Bid orders",
        "Bid price",
        "Ask price",
        "Ask orders",
        "Ask size",
    ]
    # best bid/ask are the first row, and best bid < best ask (never crossed)
    assert ladder.iloc[0]["Bid price"] < ladder.iloc[0]["Ask price"]


def test_trade_tape_rows_newest_first() -> None:
    from plotting import seed_demo_book, trade_tape_rows

    from limitbook import OrderBook, Side

    book = OrderBook()
    seed_demo_book(book)
    result = book.submit_market(Side.BUY, quantity=25)  # sweeps 2+ levels -> 2+ trades
    assert len(result.trades) >= 2

    tape = trade_tape_rows(list(result.trades))
    assert len(tape) == len(result.trades)
    # newest trade (highest trade_id) is the first row
    assert tape.iloc[0]["Trade #"] == result.trades[-1].trade_id
    assert tape.iloc[-1]["Trade #"] == result.trades[0].trade_id


def test_seed_demo_book_is_deterministic_and_never_crossed() -> None:
    from plotting import seed_demo_book

    from limitbook import OrderBook

    book_a = OrderBook()
    seed_demo_book(book_a)
    book_b = OrderBook()
    seed_demo_book(book_b)

    assert book_a.depth() == book_b.depth()
    assert not book_a.is_crossed()
    assert book_a.best_bid() < book_a.best_ask()


def test_full_pipeline_seed_then_submit_then_build_every_figure() -> None:
    """End-to-end pure-function smoke test: seed a book, submit a handful
    of orders of every kind (crossing limit, resting limit, market
    sweep, cancel), and confirm every figure/table builder still runs
    clean on the resulting state — this is the "a few order submissions
    without exception" check against the actual data-prep layer.
    """
    from plotting import build_depth_figure, ladder_rows, seed_demo_book, trade_tape_rows

    from limitbook import OrderBook, Side

    book = OrderBook()
    seed_demo_book(book)
    all_trades = []

    r1 = book.submit_limit(Side.BUY, price=10001, quantity=5)  # crosses, hits an ask
    all_trades.extend(r1.trades)
    r2 = book.submit_limit(Side.SELL, price=9998, quantity=3)  # crosses, hits a bid
    all_trades.extend(r2.trades)
    r3 = book.submit_limit(Side.BUY, price=9990, quantity=7)  # rests, no cross
    all_trades.extend(r3.trades)
    r4 = book.submit_market(Side.SELL, quantity=20)  # sweeps multiple bid levels
    all_trades.extend(r4.trades)
    book.cancel(r3.order.order_id)  # cancel the resting order from r3

    depth = book.depth(levels=15)
    fig = build_depth_figure(depth, levels=15)
    assert fig is not None

    ladder = ladder_rows(depth, levels=10)
    assert ladder is not None

    tape = trade_tape_rows(all_trades, max_rows=25)
    assert len(tape) == len(all_trades)

    assert not book.is_crossed()


def test_dashboard_module_imports_cleanly() -> None:
    """``dashboard.py`` calls ``st.set_page_config`` and ``main()`` at
    import time (as Streamlit page scripts do), which only succeeds
    inside a Streamlit script-run context. We use Streamlit's own
    ``AppTest`` harness (``streamlit.testing.v1``) to run it in a
    simulated session rather than a bare ``import dashboard``, which
    would raise ``StreamlitAPIException`` outside that context.
    """
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_DIR / "dashboard.py"))
    at.run(timeout=15)
    assert not at.exception


def test_dashboard_seed_button_then_submit_order_end_to_end() -> None:
    """Simulate real sidebar interaction end to end: click "Seed demo
    book", then submit a crossing limit order, and confirm the app
    re-runs without raising and the metrics/trade tape reflect it.
    """
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_DIR / "dashboard.py"))
    at.run(timeout=15)
    assert not at.exception

    # "Seed demo book" is the first button inside the sidebar's button row
    seed_button = next(b for b in at.sidebar.button if b.label == "Seed demo book")
    seed_button.click().run(timeout=15)
    assert not at.exception

    # best bid/ask metrics should now be populated (not the "—" placeholder)
    metric_values = {m.label: m.value for m in at.main.metric}
    assert metric_values["Best bid"] != "—"
    assert metric_values["Best ask"] != "—"

    # the L2 depth chart and book ladder should both have actually
    # rendered (not just been skipped down the "book is empty" branch).
    # AppTest's typed accessors don't cover st.plotly_chart, so this uses
    # the generic element-tree lookup by Streamlit's internal proto name.
    assert len(at.main.get("plotly_chart")) == 1
    assert len(at.main.dataframe) == 1  # the styled book-ladder table

    # submit a market buy for a small quantity via the sidebar radio + button
    side_radio = next(r for r in at.sidebar.radio if r.label == "Side")
    side_radio.set_value("Buy").run(timeout=15)
    type_radio = next(r for r in at.sidebar.radio if r.label == "Type")
    type_radio.set_value("Market").run(timeout=15)
    qty_input = next(n for n in at.sidebar.number_input if n.label == "Quantity")
    qty_input.set_value(15).run(timeout=15)

    submit_button = next(b for b in at.sidebar.button if b.label == "Submit order")
    submit_button.click().run(timeout=15)
    assert not at.exception
