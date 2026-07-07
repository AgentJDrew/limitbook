#!/usr/bin/env python3
"""Runnable walkthrough: build a book, submit a sequence of orders, and
print the resulting trades and L2 depth after each step.

Run with:

    python examples/demo.py
"""

from __future__ import annotations

from limitbook import OrderBook, Side, SubmitResult


def show_depth(book: OrderBook, levels: int = 5) -> None:
    snap = book.depth(levels)
    print(f"  best bid: {snap.best_bid}   best ask: {snap.best_ask}   "
          f"spread: {snap.spread}   mid: {snap.mid}")
    print("  bids                    asks")
    max_rows = max(len(snap.bids), len(snap.asks), 1)
    for i in range(max_rows):
        bid = snap.bids[i] if i < len(snap.bids) else None
        ask = snap.asks[i] if i < len(snap.asks) else None
        bid_str = f"{bid.quantity:>6} @ {bid.price:<6}" if bid else " " * 15
        ask_str = f"{ask.price:<6} @ {ask.quantity:<6}" if ask else ""
        print(f"  {bid_str}    {ask_str}".rstrip())


def show_result(label: str, result: SubmitResult) -> None:
    print(f"\n{label}")
    print(f"  order   -> {result.order}")
    print(f"  status  -> {result.status.value}  (resting={result.resting})")
    if result.trades:
        for t in result.trades:
            print(
                f"  TRADE   -> price={t.price} qty={t.quantity} "
                f"aggressor={t.aggressor_side.name}(#{t.aggressor_order_id}) "
                f"maker=#{t.maker_order_id}"
            )
    else:
        print("  TRADE   -> (none)")


def main() -> None:
    book = OrderBook()

    print("=== Building resting liquidity ===")
    show_result("1) SELL LIMIT 10 @ 101", book.submit_limit(Side.SELL, price=101, quantity=10))
    show_result("2) SELL LIMIT 5 @ 102", book.submit_limit(Side.SELL, price=102, quantity=5))
    show_result("3) BUY  LIMIT 8 @ 99", book.submit_limit(Side.BUY, price=99, quantity=8))
    show_result("4) BUY  LIMIT 3 @ 98", book.submit_limit(Side.BUY, price=98, quantity=3))
    print("\nBook after resting orders:")
    show_depth(book)

    print("\n=== A limit order that crosses the spread ===")
    r5 = book.submit_limit(Side.BUY, price=101, quantity=4)
    show_result("5) BUY LIMIT 4 @ 101 (crosses, matches the resting SELL @ 101)", r5)
    print("\nBook after the cross:")
    show_depth(book)

    print("\n=== A market order sweeping multiple levels ===")
    r6 = book.submit_market(Side.BUY, quantity=10)
    show_result("6) BUY MARKET 10 (sweeps remainder @ 101, then partially fills @ 102)", r6)
    print("\nBook after the sweep:")
    show_depth(book)

    print("\n=== Cancel + modify (cancel-replace) ===")
    r7 = book.submit_limit(Side.BUY, price=99, quantity=6)
    show_result("7) BUY LIMIT 6 @ 99 (queues behind order #3 at the same price)", r7)
    print(f"\n  front of 99 bid queue: order #{book.order_at_front(Side.BUY, 99).order_id} "
          f"(should be order #3's id)")

    cancelled = book.cancel(r7.order.order_id)
    print(
        f"\n8) CANCEL order #{cancelled.order_id} -> "
        f"removed, {cancelled.remaining_qty} qty freed"
    )

    r9 = book.submit_limit(Side.SELL, price=102, quantity=5)
    print("\n9) SELL LIMIT 5 @ 102 (joins queue behind the earlier order #2 at 102)")
    modified = book.modify(r9.order.order_id, new_price=102, new_quantity=8)
    print(
        f"10) MODIFY order #{r9.order.order_id} -> qty 5->8 @ same price 102: "
        f"gets NEW id #{modified.order.order_id}, moves to the BACK of the 102 queue "
        f"(loses time priority)"
    )

    print("\nFinal book state:")
    show_depth(book)
    print(f"\nInvariant check: is_crossed() = {book.is_crossed()}  "
          f"(must be False)")
    print(f"Total resting quantity: {book.total_resting_qty()}")


if __name__ == "__main__":
    main()
