"""LLM price table: llm_prices.yaml next to this file, overridden and
extended by the file in LLM_PRICES_FILE (if set)."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("reqly.collector")

DEFAULT_PRICES = Path(__file__).with_name("llm_prices.yaml")
PER_TOKENS = 1_000_000


@dataclass(frozen=True)
class Price:
    input: float  # USD per 1M input tokens
    output: float  # USD per 1M output tokens
    # Announced price changes: (effective date, input, output), oldest first.
    # Usage is costed at the price in force on its day, so a change applies
    # from its date on and never rewrites the cost of earlier usage.
    changes: tuple[tuple[date, float, float], ...] = field(default=())

    def at(self, when: date | datetime | None = None) -> Price:
        """The price in force on `when` (a day or a time; None: now)."""
        if not self.changes:
            return self
        if when is None:
            when = datetime.now(timezone.utc)
        day = when.date() if isinstance(when, datetime) else when
        current = Price(self.input, self.output)
        for effective, input_price, output_price in self.changes:
            if day >= effective:
                current = Price(input_price, output_price)
        return current

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        """At this entry's base price; use at(day).cost(...) for dated usage."""
        return (input_tokens * self.input + output_tokens * self.output) / PER_TOKENS


# What may follow a table key in a model name and still be "the same model":
# dated snapshots (-2024-08-06, -20250514, -09-2025), -001, -latest,
# -preview, -exp, Bedrock's -v1:0. Anything else ("-mini", "-lite", ".7")
# is a different model.
_SNAPSHOT_SUFFIX = re.compile(
    r"(?:-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{2}-\d{4}|\d{3}|latest|preview|exp|v\d+(?::\d+)?))*"
)
# "openai/gpt-4o", "meta-llama/...", Bedrock "anthropic.claude-...", "us.anthropic.claude-..."
_PROVIDER_PREFIX = re.compile(r"^(?:[\w.-]+/|(?:(?:us|eu|apac|global)\.)?anthropic\.)")


class PriceTable:
    def __init__(self, prices: dict[str, Price], as_of: str | None = None) -> None:
        self.prices = {k.lower(): v for k, v in prices.items()}
        self.as_of = as_of
        # longest first, so "gpt-4o-2024-05-13" wins over "gpt-4o"
        self._keys = sorted(self.prices, key=len, reverse=True)

    def lookup(self, model: str | None) -> tuple[str, Price] | None:
        """(matched table key, price), or None for an unpriced model."""
        if not model:
            return None
        name = model.strip().lower()
        candidates = [name]
        bare = _PROVIDER_PREFIX.sub("", name)
        if bare != name:
            candidates.append(bare)
        for candidate in candidates:
            for key in self._keys:
                if candidate.startswith(key) and _SNAPSHOT_SUFFIX.fullmatch(candidate[len(key):]):
                    return key, self.prices[key]
        return None


def _changes(raw) -> tuple[tuple[date, float, float], ...]:
    """`from: {2027-01-01: {input: 1.5, output: 7.5}}` as sorted (date, input, output)."""
    if not raw:
        return ()
    out = []
    for when, entry in raw.items():
        day = when if isinstance(when, date) else date.fromisoformat(str(when))
        out.append((day, float(entry["input"]), float(entry["output"])))
    return tuple(sorted(out))


def _read(path: Path) -> tuple[dict[str, Price], str | None]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    prices = {}
    for model, entry in (data.get("models") or {}).items():
        try:
            prices[str(model)] = Price(
                input=float(entry["input"]), output=float(entry["output"]), changes=_changes(entry.get("from"))
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            logger.warning("LLM prices: ignoring malformed entry %r in %s", model, path)
    as_of = data.get("as_of")
    return prices, str(as_of) if as_of is not None else None


@lru_cache(maxsize=1)
def price_table() -> PriceTable:
    prices, as_of = _read(DEFAULT_PRICES)
    override = os.environ.get("LLM_PRICES_FILE")
    if override:
        try:
            extra, extra_as_of = _read(Path(override))
            prices.update(extra)
            as_of = extra_as_of or as_of
        except Exception:
            logger.exception("LLM prices: could not read LLM_PRICES_FILE=%s, using defaults", override)
    return PriceTable(prices, as_of)
