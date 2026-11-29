"""Token cost. Local models are always $0. Cloud models use the notional rate."""

from __future__ import annotations


def is_cloud_model(model: str) -> bool:
    """A cloud name is a :cloud tag, in any case, or an Ollama -cloud tag.

    Surrounding space is ignored. ``gpt-oss:20b:CLOUD``, ``gpt-oss:20b-cloud``,
    and ``gpt-oss:20b:latest-cloud`` are all billed names.
    """
    labels = model.strip().casefold().split(":")
    return any(label == "cloud" or label.endswith("-cloud") for label in labels if label)


def is_billed(model: str, provider: str) -> bool:
    return provider == "cloud" or is_cloud_model(model)


def cost_usd(
    billed: bool,
    input_tokens: int,
    output_tokens: int,
    price_input_per_mtok: float,
    price_output_per_mtok: float,
) -> float:
    if not billed:
        return 0.0
    raw = (
        input_tokens / 1_000_000 * price_input_per_mtok
        + output_tokens / 1_000_000 * price_output_per_mtok
    )
    return round(raw, 8)


def usage_record(
    *,
    node: str,
    model: str,
    provider: str,
    via: str,
    input_tokens: int,
    output_tokens: int,
    price_input_per_mtok: float,
    price_output_per_mtok: float,
) -> dict:
    billed = is_billed(model, provider)
    return {
        "node": node,
        "model": model,
        "provider": "cloud" if billed else "local",
        "via": via,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cost_usd": cost_usd(
            billed,
            int(input_tokens),
            int(output_tokens),
            price_input_per_mtok,
            price_output_per_mtok,
        ),
    }
