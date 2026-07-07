"""limitbook: a zero-dependency limit-order-book matching engine.

Strict price-time priority matching over integer tick prices, with
LIMIT / MARKET orders, cancel, and cancel-replace (modify). See the
project README for the full write-up of matching semantics, the
maker-price convention, and the complexity of each operation.

Typical usage::

    from limitbook import OrderBook, Side

    book = OrderBook()
    book.submit_limit(Side.SELL, price=101, quantity=10)
    result = book.submit_limit(Side.BUY, price=101, quantity=4)
    print(result.trades)       # [Trade(price=101, quantity=4, ...)]
    print(book.best_ask())     # 101 (6 left resting)
"""

from .book import OrderBook
from .depth import DepthLevel, DepthSnapshot
from .exceptions import (
    BookInvariantError,
    InvalidOrderError,
    LimitBookError,
    OrderNotFoundError,
)
from .orders import Order
from .result import SubmitResult
from .trade import Trade
from .types import OrderId, OrderStatus, OrderType, Price, Quantity, Side

__version__ = "0.1.0"

__all__ = [
    "OrderBook",
    "Order",
    "Trade",
    "SubmitResult",
    "DepthLevel",
    "DepthSnapshot",
    "Side",
    "OrderType",
    "OrderStatus",
    "Price",
    "Quantity",
    "OrderId",
    "LimitBookError",
    "InvalidOrderError",
    "OrderNotFoundError",
    "BookInvariantError",
    "__version__",
]
