"""Token cost estimates.

Prices are USD per 1M tokens and are ESTIMATES only: the authoritative numbers
come from billing (M5.2). Unknown models return ``None`` rather than a guess.
"""

from __future__ import annotations

_PRICES_PER_MILLION: dict[tuple[str, str], tuple[float, float]] = {
    ("openai", "gpt-4o"): (2.50, 10.00),
    ("openai", "gpt-4o-mini"): (0.15, 0.60),
    ("anthropic", "claude-sonnet"): (3.00, 15.00),
    ("google", "gemini-flash"): (0.10, 0.40),
}


def estimate_cost_usd(provider: str, model: str, usage: dict[str, int]) -> float | None:
    """Estimated USD cost for one call, or None when the model has no price entry."""
    price = _PRICES_PER_MILLION.get((provider, model))
    if price is None:
        return None
    input_price, output_price = price
    cost = (
        usage.get("input_tokens", 0) / 1_000_000 * input_price
        + usage.get("output_tokens", 0) / 1_000_000 * output_price
    )
    return round(cost, 6)
