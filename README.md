# limitbook

[![CI](https://github.com/AgentJDrew/limitbook/actions/workflows/ci.yml/badge.svg)](https://github.com/AgentJDrew/limitbook/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Typed](https://img.shields.io/badge/typing-py.typed-informational)](src/limitbook/py.typed)

A **limit-order-book matching engine** implementing strict **price-time
priority**, the matching discipline used by essentially every modern
equity, futures, and crypto exchange. Zero runtime dependencies — the
whole engine is built on `heapq` and `collections.deque` from the standard
library.

This is not a toy that only handles the happy path. It correctly handles
partial fills, multi-level sweeps, cancel-replace time-priority loss, and
is checked against invariant/property tests over long randomized order
sequences (see [Validation](#validation)).

```bash
pip install limitbook
```

- [Quick example](#quick-example)
- [Dashboard](#dashboard)
- [Price-time priority, explained](#price-time-priority-explained)
- [The maker-price convention](#the-maker-price-convention)
- [Cancel-replace (modify) semantics](#cancel-replace-modify-semantics)
- [API surface](#api-surface)
- [Complexity](#complexity)
- [Validation](#validation)
- [Scope & limitations](#scope--limitations)

## Quick example

```python
from limitbook import OrderBook, Side

book = OrderBook()

# Resting liquidity: two sell orders at the same price, arriving in order.
book.submit_limit(Side.SELL, price=101, quantity=10)   # order #1, first in line at 101
book.submit_limit(Side.SELL, price=102, quantity=5)     # order #2

# A limit order that crosses the spread: matches immediately.
result = book.submit_limit(Side.BUY, price=101, quantity=4)
result.trades
# (Trade(trade_id=1, price=101, quantity=4, aggressor_side=<Side.BUY: 1>,
#        aggressor_order_id=3, maker_order_id=1),)

book.best_bid(), book.best_ask()
# (None, 101)   # order #1 has 6 left resting @ 101; nothing rests on the bid side

# A market order sweeps multiple price levels, best price first.
result = book.submit_market(Side.BUY, quantity=10)
[(t.price, t.quantity) for t in result.trades]
# [(101, 6), (102, 4)]   # finishes order #1 @ 101, then eats 4 of the 5 @ 102

book.depth()
# DepthSnapshot(bids=(), asks=(DepthLevel(price=102, quantity=1, order_count=1),))
```

Run `python examples/demo.py` for a longer walkthrough (resting liquidity,
a crossing limit, a multi-level market sweep, cancel, and modify) with
full trade + book-state output printed at every step.

## Dashboard

A Streamlit + Plotly visualization layer lives in `app/` — it is an
**optional extra**, not part of the core engine. The core `limitbook`
package itself has zero runtime dependencies (`dependencies = []` in
`pyproject.toml`); `streamlit`/`plotly` are only pulled in by
`pip install "limitbook[app]"` or `pip install -r app/requirements.txt`,
and `app/dashboard.py` imports the engine like any other consumer — it
never becomes a dependency *of* `limitbook`.

```bash
pip install -e ".[app]"       # or: pip install -r app/requirements.txt
streamlit run app/dashboard.py
```

What it shows:

- **Metrics row** — best bid, best ask, spread, and mid, live.
- **L2 depth chart** — the classic cumulative stepped-area view: green
  bids stepping down in price away from the mid, red asks stepping up,
  built with Plotly on a transparent/dark background.
- **Book ladder** — the top 10 price levels per side, bid columns and ask
  columns side by side, colored green/red, with per-level size and order
  count.
- **Trade tape** — the running list of fills, most recent first.
- **Sidebar order entry** — submit LIMIT or MARKET orders (side, price,
  quantity) and watch the book, depth chart, and tape update in place; a
  "Seed demo book" button populates a realistic two-sided book instantly,
  and "Reset book" clears it. The book lives in `st.session_state` so it
  survives every Streamlit rerun instead of resetting on each click.

The theme (`.streamlit/config.toml`) is a custom dark palette — background
`#0e1117`, panel `#161b22`, text `#e6edf3`, one teal accent `#2dd4bf`
(`primaryColor`), Inter for the typeface — deliberately not Streamlit's
default gray.

**Live demo:** deploy for free on
[Streamlit Community Cloud](https://streamlit.io/cloud) by pointing it at
this repo with **Main file path** set to `app/dashboard.py` — it reads
`app/requirements.txt` (which includes an editable install of the repo
itself, so `from limitbook import ...` resolves) and `.streamlit/config.toml`
automatically, no extra configuration needed. *(No public deployment is
linked here yet — this repo is currently local-only; add the deployed URL
here once it's live.)*

**Verification:** `tests/test_app_smoke.py` imports `app/plotting.py` and
`app/dashboard.py`, builds every figure/table against an empty book, a
seeded book, and a book after order submissions, and drives the sidebar
end-to-end (click "Seed demo book", submit an order) via Streamlit's own
`streamlit.testing.v1.AppTest` harness — all without a browser. These
tests are skipped, not failed, in a core-only environment
(`pytest.importorskip`), so they never affect the "zero dependency" claim
for the engine itself.

## Price-time priority, explained

Two rules, applied in order, decide who trades with whom:

1. **Price priority.** The book always matches an aggressive order against
   the *best available price* on the opposite side first — the highest
   bid a seller can hit, or the lowest ask a buyer can lift. A marketable
   order that can't be fully filled at the best price **sweeps** to the
   next-best price level, and the next, until it is filled or the
   opposite side runs out of liquidity.
2. **Time priority.** Within a single price level, orders form a strict
   FIFO queue: whoever got there first fills first. If two orders rest at
   the same price, the one with the earlier arrival time is filled before
   the one that arrived later, in full, before the later order receives
   anything.

This engine represents each side of the book as a `dict[price, PriceLevel]`
where `PriceLevel` is a `collections.deque` — append-to-back on arrival,
pop-from-front on fill — which gives exact FIFO ordering "for free" from
the data structure, rather than needing a separate timestamp comparison.
A monotonic `entry_seq` counter (not wall-clock time) is the authoritative
tie-breaker, which is also what makes the engine **deterministic**: replay
the same sequence of calls and you get bit-identical trades and ids,
independent of real time or hash-ordering.

Finding the *best* price across potentially many resting price levels is
where the second structure comes in: each side also keeps a `heapq`
min-heap of prices (bids store negated prices, turning a min-heap into an
effective max-heap). A price level that empties out is not eagerly
removed from the heap — that would cost O(n) — instead the heap entry is
left in place and **lazily discarded** the next time it would be
popped and found stale against the dict. This is the standard
"priority queue with deletion" technique and is what keeps `best_bid()` /
`best_ask()` at O(log n) amortized rather than O(n).

## The maker-price convention

**Every trade prints at the resting (maker/passive) order's price — never
the aggressor's price.** This mirrors real exchange behavior: an
aggressive order takes whatever the book is quoting, it does not set the
print.

```python
book = OrderBook()
book.submit_limit(Side.SELL, price=100, quantity=10)   # maker is asking 100

# aggressor is willing to pay up to 105 — but only pays what the maker asked
result = book.submit_limit(Side.BUY, price=105, quantity=10)
result.trades[0].price   # 100, not 105
```

The consequence that trips up naive implementations: on a **multi-level
sweep**, each fill prices at *its own* level, not the first level touched
and not the aggressor's limit price. A market order (which has no price
at all — `Order.price is None`) sweeping asks at 100, 101, 102 generates
three trades at three *different* prices.

## Cancel-replace (modify) semantics

`OrderBook.modify(order_id, new_price, new_quantity)` is implemented as an
atomic **cancel of the old order, followed by a brand-new
`submit_limit`** at the new price/quantity — not an in-place mutation.

This means **any** modification, including a quantity change at an
*unchanged* price, allocates a new order id and moves the order to the
**back of its price level's queue**, losing whatever time priority it had
built up. Real exchanges do this deliberately: it prevents a trader from
using "modify" to cheaply keep a stale order's place in line while
quietly changing its terms. Only a genuine cancel + fresh order — which
is exactly what `modify` does under the hood — is fair to every order
that was already queued behind it.

```python
book = OrderBook()
first = book.submit_limit(Side.SELL, price=100, quantity=5).order    # #1, front of queue
second = book.submit_limit(Side.SELL, price=100, quantity=5).order   # #2, behind #1

book.modify(first.order_id, new_price=100, new_quantity=8)  # same price, bigger size

book.order_at_front(Side.SELL, 100).order_id == second.order_id   # True — #2 is now first in line
```

If the new price happens to be marketable, `modify`'s re-submission
matches immediately, exactly like any other crossing limit order — the
returned `SubmitResult` carries whatever trades result.

## API surface

```python
from limitbook import (
    OrderBook,        # the engine
    Side,             # Side.BUY / Side.SELL
    Order, Trade,      # data records
    SubmitResult,      # return value of submit_limit / submit_market
    DepthSnapshot, DepthLevel,   # L2 depth
    OrderStatus, OrderType,      # enums
    LimitBookError, InvalidOrderError, OrderNotFoundError,  # exceptions
)

book = OrderBook()

# Submitting orders
book.submit_limit(side, price, quantity) -> SubmitResult
book.submit_market(side, quantity) -> SubmitResult

# Managing resting orders
book.cancel(order_id) -> Order                              # raises OrderNotFoundError
book.modify(order_id, new_price, new_quantity) -> SubmitResult   # raises OrderNotFoundError

# Market data / book state
book.best_bid() -> int | None
book.best_ask() -> int | None
book.spread() -> int | None
book.mid() -> float | None
book.depth(levels=None) -> DepthSnapshot     # L2 snapshot, best-first, optionally truncated
book.order_at_front(side, price) -> Order | None   # next order to fill at a price
book.get_order(order_id) -> Order | None
book.total_resting_qty() -> int
book.is_crossed() -> bool                    # sanity check; should always be False
```

`SubmitResult` carries `.order` (final state, post-fill), `.trades`
(tuple, execution order), `.status` (`FILLED` / `PARTIALLY_FILLED` /
`RESTING` / `CANCELLED`), and `.resting` (bool).

Prices are **integer ticks**, not floats — see the docstring in
`limitbook/types.py` for why (float dict/heap keys invite silent
binary-representation bugs). Convert a "real" decimal price to ticks
before submitting (`price_ticks = round(price_dollars / tick_size)`).

## Complexity

| Operation | Complexity | Notes |
|---|---|---|
| `submit_limit` (no cross) | O(log n) | one heap push if the price level is new, else O(1) dict lookup + O(1) deque append |
| `submit_limit` / `submit_market` (crosses k levels, m orders touched) | O(k log n + m) | O(log n) amortized per level visited to find the next best price (lazy heap cleanup), O(1) per order matched |
| `best_bid()` / `best_ask()` | O(log n) amortized | lazy deletion: each stale heap entry is popped at most once over the life of the book |
| `spread()` / `mid()` | O(log n) amortized | two `best_*` calls |
| `cancel(order_id)` | O(k) | O(1) to locate the order's price level via the id index, O(k) to scan-remove it from that level's deque (k = orders resting at that one price) |
| `modify(order_id, ...)` | O(k + log n) | a `cancel` plus a fresh `submit_limit` |
| `depth(levels)` | O(P log P) | P = number of distinct price levels on that side; sorts price keys for a snapshot (not on the hot matching path) |
| `total_resting_qty()` | O(n) | sums every resting order; a bookkeeping/audit operation, not hot-path |

`n` = number of distinct **price levels** resting on one side (what
governs heap size); `k` = orders resting at **one** price level; `m` =
orders actually matched by one submission. Real books are deep in orders
but shallow in distinct prices, so `k` and `m` dominate in practice while
`log n` stays small.

## Validation

```
pytest -v
```

Coverage, organized by the semantics they lock down:

- **`test_limit_crosses_and_rests.py`** — a crossing limit order matches, any
  unfilled residual rests at its own price; an order priced exactly at the
  touch is marketable (`>=`, not strictly better).
- **`test_price_time_priority.py`** — orders at the same price fill strictly
  oldest-first; a partially-filled front order keeps its place in line
  rather than being demoted.
- **`test_market_order_sweep.py`** — a market order sweeps multiple price
  levels best-price-first, with correct partial fills at the boundary
  level.
- **`test_maker_price_convention.py`** — every trade prints at the maker's
  price, including a regression guard against "blending" every fill in a
  sweep to one price.
- **`test_cancel.py`** — cancel removes exactly the targeted order and
  leaves every other order's priority and quantity untouched; cancelling
  an already-filled/cancelled/unknown id raises `OrderNotFoundError`.
- **`test_modify_cancel_replace.py`** — modify allocates a new order id and
  requeues at the back, even at an unchanged price; a marketable modify
  matches immediately.
- **`test_empty_book_and_validation.py`** — a market order against an empty
  book (or an empty one-sided book) is a no-op, not a crash; non-positive
  price/quantity is rejected via `InvalidOrderError` without mutating book
  state.
- **`test_invariants_property.py`** — **property-style testing** of the
  book's core integrity invariants, checked after *every single operation*
  in long randomized sequences (not just at the end):
  1. **Never crossed**: `best_bid < best_ask` whenever both sides are non-empty.
  2. **Quantity conservation**: `submitted == filled + resting + cancelled`,
     tracked across the whole run.
  3. **Non-negative quantities**: no order's `remaining_qty` ever goes negative
     or exceeds its original size.
  4. **Price-time order preserved**: within any price level, `entry_seq` is
     always non-decreasing front-to-back — a fill never reorders the queue.

  Two harnesses exercise this: a hand-rolled seeded `random.Random` harness
  (explicit seeds `1`, `42`, `20260707`, 500-1000 ops each) that tracks
  submitted/filled/cancelled quantities precisely for the conservation
  check, and a [Hypothesis](https://hypothesis.readthedocs.io/)
  `@given`-based property test that searches for (and would automatically
  shrink) any violating sequence of up to 200 mixed limit/market/cancel
  operations.
- **`test_app_smoke.py`** (optional — see [Dashboard](#dashboard)) — the
  Streamlit + Plotly dashboard's data-prep layer builds valid figures/
  tables against empty, seeded, and post-trade books; the dashboard page
  itself is driven end-to-end (seed button, order submission) via
  `streamlit.testing.v1.AppTest` with no browser required. Skipped, not
  failed, when `streamlit`/`plotly` aren't installed.

Also run before every commit:

```bash
mypy src/limitbook     # strict mode
ruff check src tests examples
bandit -r . -c pyproject.toml     # tests/ excluded — see [tool.bandit] in pyproject.toml
```

CI (`.github/workflows/ci.yml`) has two jobs: `test` runs the core suite
plus `mypy`/`ruff` on Python 3.10-3.13 with **no** streamlit/plotly
installed (proving the zero-dependency claim); `dashboard` separately
installs the `app` extra and runs `test_app_smoke.py` + lints `app/`, so a
dashboard issue never blocks the core engine's build.

## Scope & limitations

This is a single-symbol, single-process, in-memory matching engine meant
to demonstrate matching-semantics correctness — it is **not** a
production exchange gateway. Explicitly out of scope:

- **Single symbol per `OrderBook`.** Multi-instrument support means one
  `OrderBook` instance per symbol at the application layer.
- **No iceberg / hidden / stop / stop-limit / IOC / FOK / GTD order types.**
  Only `LIMIT` and `MARKET`, as specified. The `OrderType` enum and
  `_validate`/`_match` internals are the natural extension points.
- **No persistence or crash recovery.** State lives in process memory;
  there is no write-ahead log or snapshotting.
- **Not thread-safe.** Matching engines in practice are single-writer by
  design (a sequencer feeds one matching thread) rather than lock-based;
  this engine follows that model and does not add internal locking.
- **No network/API layer.** This is a library, not a server — wrap it in
  whatever transport (FIX, WebSocket, gRPC) your application needs.
- **No self-trade prevention.** An aggressor can match against its own
  resting order if submitted under the same book; there is no
  originator-id check to block it.
- **Integer-tick prices only**, by design (see [above](#quick-example));
  no built-in decimal/float price mode.

## Development

```bash
git clone https://github.com/AgentJDrew/limitbook.git
cd limitbook
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` on macOS/Linux
pip install -e ".[dev]"
pytest
```

To also work on the dashboard: `pip install -e ".[dev,app]"` and
`streamlit run app/dashboard.py`.

## License

MIT — see [LICENSE](LICENSE).
