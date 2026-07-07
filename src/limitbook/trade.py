"""Trade record produced by matching.

Maker-price convention
-----------------------
Every trade prints at the **resting (passive/maker) order's price**, never
the aggressor's price. This mirrors real exchange behaviour: a marketable
order "takes" liquidity at whatever price the book is quoting, it does not
set the print. Concretely:

* An aggressive BUY (LIMIT crossing the spread, or MARKET) matches against
  resting SELL orders and each trade prints at that resting SELL's price.
* An aggressive SELL matches against resting BUY orders and each trade
  prints at that resting BUY's price.

This matters most on a multi-level sweep: a marketable order that walks
three ask levels at 100.05, 100.06, 100.07 generates three trades at three
*different* prices — the fills are not all priced at the best level, and
they are not priced at whatever the aggressor "asked for" (a MARKET order
has no price at all).
"""

from __future__ import annotations

from dataclasses import dataclass

from .types import OrderId, Price, Quantity, Side

__all__ = ["Trade"]


@dataclass(frozen=True)
class Trade:
    """An immutable record of a single match between two orders.

    Parameters
    ----------
    trade_id:
        Monotonic sequence number, unique per trade, in generation order.
    price:
        Execution price in ticks — always the resting (maker) order's
        price. See module docstring.
    quantity:
        Size of this fill. May be less than either order's original size
        (partial fill against one or both sides).
    aggressor_side:
        The side that initiated the match (crossed the spread / submitted
        a MARKET order). The resting side is ``aggressor_side.opposite``.
    aggressor_order_id:
        Order id of the taker (aggressive) order.
    maker_order_id:
        Order id of the resting order that was matched against.
    """

    trade_id: int
    price: Price
    quantity: Quantity
    aggressor_side: Side
    aggressor_order_id: OrderId
    maker_order_id: OrderId

    @property
    def maker_side(self) -> Side:
        return self.aggressor_side.opposite
