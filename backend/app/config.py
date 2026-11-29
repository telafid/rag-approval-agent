"""Environment configuration.

Ollama Cloud is optional and billed per token. It has no free allowance, and
its catalog does not include the small local models or an embedding model.
Every node defaults to a local SLM. Set a node's provider to ``cloud`` only
when you intend to pay for that node.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

LOCAL_SLMS = (
    "qwen3:4b",
    "llama3.2:3b",
    "gemma3:4b",
    "phi4-mini",
    "granite3.2:2b",
)
CLOUD_MODELS = (
    "gpt-oss:20b",
    "gemma4:31b",
    "glm-5.3-flash",
    "minimax-m3.1-flash",
)
EMBED_MODEL = "nomic-embed-text"
NODE_NAMES = ("classify", "grade", "reason", "propose", "respond")


@dataclass(frozen=True)
class ModelSpec:
    model: str
    provider: str


@dataclass(frozen=True)
class Settings:
    demo_mode: str
    demo_pace: float
    ollama_host: str
    ollama_cloud_host: str
    ollama_api_key: str
    nodes: dict[str, ModelSpec]
    embed: ModelSpec
    price_input_per_mtok: float
    price_output_per_mtok: float
    num_ctx: int
    request_timeout_s: float
    approval_timeout_s: float

    @property
    def cloud_key_set(self) -> bool:
        return bool(self.ollama_api_key)


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip()


def _provider(name: str, default: str = "local") -> str:
    value = _env(name, default).lower()
    if value not in {"local", "cloud"}:
        raise ValueError(f"{name} must be 'local' or 'cloud', got {value!r}")
    return value


def load_settings() -> Settings:
    nodes = {
        node: ModelSpec(
            model=_env(f"NODE_{node.upper()}_MODEL", "qwen3:4b"),
            provider=_provider(f"NODE_{node.upper()}_PROVIDER", "local"),
        )
        for node in NODE_NAMES
    }
    return Settings(
        demo_mode=_env("DEMO_MODE", "auto").lower(),
        demo_pace=float(_env("DEMO_PACE", "1")),
        ollama_host=_env("OLLAMA_HOST", "http://localhost:11434").rstrip("/"),
        ollama_cloud_host=_env("OLLAMA_CLOUD_HOST", "https://ollama.com").rstrip("/"),
        ollama_api_key=_env("OLLAMA_API_KEY", ""),
        nodes=nodes,
        embed=ModelSpec(
            model=_env("EMBED_MODEL", EMBED_MODEL),
            provider=_provider("EMBED_PROVIDER", "local"),
        ),
        price_input_per_mtok=float(_env("CLOUD_PRICE_INPUT_PER_MTOK", "0.10")),
        price_output_per_mtok=float(_env("CLOUD_PRICE_OUTPUT_PER_MTOK", "0.40")),
        num_ctx=int(_env("OLLAMA_NUM_CTX", "4096")),
        request_timeout_s=float(_env("OLLAMA_TIMEOUT_S", "180")),
        approval_timeout_s=float(_env("APPROVAL_TIMEOUT_S", "3600")),
    )


def public_config(settings: Settings, mode: str, ollama_reachable: bool) -> dict:
    """Config safe to send to the browser. The API key is never included."""
    return {
        "mode": mode,
        "ollama_reachable": ollama_reachable,
        "ollama_host": settings.ollama_host,
        "ollama_cloud_host": settings.ollama_cloud_host,
        "cloud_key_set": settings.cloud_key_set,
        "cloud_is_billed": True,
        "cloud_has_free_tier": False,
        "price_input_per_mtok": settings.price_input_per_mtok,
        "price_output_per_mtok": settings.price_output_per_mtok,
        "price_note": (
            "Notional USD per 1M tokens, applied only to billed models "
            "(provider=cloud, or a model name ending in :cloud). "
            "Local SLMs are $0. These rates are placeholders, not an Ollama price list."
        ),
        "nodes": {
            name: {"model": spec.model, "provider": spec.provider}
            for name, spec in settings.nodes.items()
        },
        "embed": {"model": settings.embed.model, "provider": settings.embed.provider},
        "local_slms": list(LOCAL_SLMS),
        "cloud_models": list(CLOUD_MODELS),
        "scenario_date": "2026-04-20",
    }
