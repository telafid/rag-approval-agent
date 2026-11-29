"""Load the fictional Quillharbor policy set."""

from __future__ import annotations

from pathlib import Path

POLICIES = Path(__file__).resolve().parent / "data" / "policies"


def load_docs() -> list[dict]:
    docs = []
    for path in sorted(POLICIES.glob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        title = text.splitlines()[0].lstrip("#").strip()
        docs.append(
            {
                "id": path.stem,
                "title": title,
                "source": path.name,
                "text": text,
            }
        )
    return docs
