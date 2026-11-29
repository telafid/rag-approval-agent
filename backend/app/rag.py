"""Local retrieval.

Live mode embeds the corpus with an Ollama embedding model (nomic-embed-text
by default) and ranks by cosine similarity. If that model is unreachable, the
same interface falls back to an in-process TF-IDF index. Demo replays use the
chunks recorded on the trace. Ollama Cloud is not used for embeddings.
"""

from __future__ import annotations

import math
import re

from app.config import Settings
from app.llm import ModelError, OllamaLLM
from app.traces import TRACES

_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_STOP = {
    "a",
    "an",
    "the",
    "of",
    "to",
    "and",
    "or",
    "for",
    "on",
    "in",
    "is",
    "are",
    "was",
    "were",
    "be",
    "this",
    "that",
    "with",
    "by",
    "as",
    "at",
    "from",
    "not",
    "do",
    "does",
    "it",
    "its",
    "their",
    "they",
    "we",
    "you",
    "your",
    "our",
}


def tokenize(text: str) -> list[str]:
    return [
        token
        for token in _TOKEN.findall(text.lower())
        if token not in _STOP and len(token) > 1
    ]


def _dot(left: dict[str, float], right: dict[str, float]) -> float:
    if len(left) > len(right):
        left, right = right, left
    return sum(value * right.get(key, 0.0) for key, value in left.items())


def _norm(vector: dict[str, float]) -> float:
    return math.sqrt(sum(value * value for value in vector.values()))


def _cosine_dense(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


class TfidfIndex:
    def __init__(self, docs: list[dict]) -> None:
        self.docs = docs
        tokenized = [tokenize(f"{doc['title']}\n{doc['text']}") for doc in docs]
        df: dict[str, int] = {}
        for tokens in tokenized:
            for token in set(tokens):
                df[token] = df.get(token, 0) + 1
        count = max(1, len(docs))
        self.idf = {token: math.log((1 + count) / (1 + freq)) + 1 for token, freq in df.items()}
        self.vectors = [self._vec(tokens) for tokens in tokenized]
        self.norms = [_norm(vector) for vector in self.vectors]

    def _vec(self, tokens: list[str]) -> dict[str, float]:
        counts: dict[str, int] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
        return {
            token: (1 + math.log(freq)) * self.idf[token]
            for token, freq in counts.items()
            if token in self.idf
        }

    def search(self, query: str, k: int) -> list[dict]:
        query_vector = self._vec(tokenize(query))
        query_norm = _norm(query_vector)
        scored: list[tuple[float, dict]] = []
        for doc, vector, doc_norm in zip(self.docs, self.vectors, self.norms, strict=True):
            score = 0.0
            if query_norm and doc_norm:
                score = _dot(query_vector, vector) / (query_norm * doc_norm)
            scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [
            {**doc, "score": round(score, 3), "used": False}
            for score, doc in scored[:k]
        ]


class Retriever:
    def __init__(
        self,
        docs: list[dict],
        settings: Settings,
        client: OllamaLLM | None = None,
        force_tfidf: bool = False,
    ) -> None:
        self.docs = docs
        self.by_id = {doc["id"]: doc for doc in docs}
        self.settings = settings
        self.client = client
        self.force_tfidf = force_tfidf or client is None
        self.tfidf = TfidfIndex(docs)
        self._doc_vectors: list[list[float]] | None = None
        self._doc_tokens = 0

    def search(
        self,
        request: str,
        example_id: str,
        demo: bool,
        k: int = 5,
    ) -> tuple[list[dict], dict]:
        if demo and example_id and example_id in TRACES:
            return self._recorded(example_id), self._recorded_usage(example_id)
        if demo or self.force_tfidf or self.client is None:
            hits = self.tfidf.search(request, k)
            fallback = not demo and self.force_tfidf
            return hits, self._offline_usage(request, demo=demo, fallback=fallback)
        try:
            return self._vector_search(request, k)
        except (ModelError, KeyError, TypeError, ValueError):
            self.force_tfidf = True
            hits = self.tfidf.search(request, k)
            return hits, self._offline_usage(request, demo=False, fallback=True)

    def _recorded(self, example_id: str) -> list[dict]:
        chunks = []
        for item in TRACES[example_id]["retrieval"]:
            doc = self.by_id[item["id"]]
            chunks.append({**doc, "score": item["score"], "used": False})
        return chunks

    def _recorded_usage(self, example_id: str) -> dict:
        embed = TRACES[example_id]["embed"]
        return {
            "model": embed["model"],
            "provider": embed["provider"],
            "via": "replay",
            "input_tokens": embed["input_tokens"],
            "output_tokens": 0,
        }

    def _offline_usage(self, request: str, *, demo: bool, fallback: bool) -> dict:
        return {
            "model": "tfidf",
            "provider": "local",
            "via": "replay" if demo else "tfidf",
            "input_tokens": max(1, len(request) // 4),
            "output_tokens": 0,
            "fallback": fallback,
        }

    def _vector_search(self, request: str, k: int) -> tuple[list[dict], dict]:
        assert self.client is not None
        first = self._doc_vectors is None
        if self._doc_vectors is None:
            vectors, doc_tokens = self.client.embed([doc["text"] for doc in self.docs])
            self._doc_vectors = vectors
            self._doc_tokens = doc_tokens
        query_vectors, query_tokens = self.client.embed([request])
        query = query_vectors[0]
        scored = [
            (_cosine_dense(query, vector), doc)
            for doc, vector in zip(self.docs, self._doc_vectors, strict=True)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        hits = [{**doc, "score": round(score, 3), "used": False} for score, doc in scored[:k]]
        tokens = query_tokens + (self._doc_tokens if first else 0)
        meta = {
            "model": self.settings.embed.model,
            "provider": self.settings.embed.provider,
            "via": "local",
            "input_tokens": tokens,
            "output_tokens": 0,
        }
        return hits, meta
