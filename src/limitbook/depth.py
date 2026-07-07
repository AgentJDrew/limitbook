"""L2 depth snapshot types (price + aggregate quantity, no per-order detail)."""

from __future__ import annotations

from dataclasses import dataclass

from .types import Price, Quantity

__all__ = ["DepthLevel", "DepthSnapshot"]


@dataclass(frozen=True)
class DepthLevel:
    """One row of an L2 depth snapshot: a price and the total resting size there."""

    price: Price
    quantity: Quantity
    order_count: int


@dataclass(frozen=True)
class DepthSnapshot:
    """A point-in-time L2 view of both sides of the book.

    ``bids`` and ``asks`` are each sorted best-first (bids descending,
    asks ascending) and truncated to the requested depth.
    """

    bids: tuple[DepthLevel, ...]
    asks: tuple[DepthLevel, ...]

    @property
    def best_bid(self) -> Price | None:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> Price | None:
        return self.asks[0].price if self.asks else None

    @property
    def spread(self) -> int | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid

    @property
    def mid(self) -> float | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return (self.best_bid + self.best_ask) / 2
