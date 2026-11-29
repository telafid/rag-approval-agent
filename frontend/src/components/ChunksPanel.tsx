import { useEffect, useRef } from "react";

import type { Chunk } from "../types";

export function ChunksPanel({ chunks, cited }: { chunks: Chunk[]; cited: string | null }) {
  const used = chunks.filter((chunk) => chunk.used).length;
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!cited) return;
    listRef.current?.querySelector<HTMLElement>(`#chunk-${CSS.escape(cited)}`)?.scrollIntoView({ block: "nearest" });
  }, [cited]);

  return (
    <section className="panel" data-testid="chunks">
      <header className="panel-head">
        <h2>Evidence</h2>
        <p className="panel-stat">
          {chunks.length === 0 ? "Waiting" : `${used} used · ${chunks.length - used} dropped`}
        </p>
      </header>
      <div className="chunk-list" ref={listRef}>
        {chunks.length === 0 && (
          <p className="empty">Retrieved policy appears here, and dropped chunks stay on the list.</p>
        )}
        {chunks.map((chunk) => (
          <article
            key={chunk.id}
            id={`chunk-${chunk.id}`}
            className={`chunk${chunk.used ? " used" : " dropped"}${cited === chunk.id ? " cited" : ""}`}
          >
            <div className="chunk-row">
              <h3>{chunk.title}</h3>
              <span className="score">{chunk.score.toFixed(2)}</span>
            </div>
            <p className="chunk-source">
              {chunk.source}
              <span className={chunk.used ? "used-flag" : "dropped-flag"}>{chunk.used ? "used" : "dropped"}</span>
            </p>
            <div className="score-track" aria-hidden="true">
              <span style={{ width: `${Math.round(chunk.score * 100)}%` }} />
            </div>
            <p className="chunk-text">{chunk.text}</p>
          </article>
        ))}
      </div>
    </section>
  );
}
