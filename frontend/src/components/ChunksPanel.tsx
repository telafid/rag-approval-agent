import type { Chunk } from "../types";

export function ChunksPanel({ chunks }: { chunks: Chunk[] }) {
  const used = chunks.filter((chunk) => chunk.used).length;
  return (
    <section className="panel" data-testid="chunks">
      <header className="panel-head">
        <div>
          <p className="kicker">Retrieved chunks</p>
          <h2>Evidence</h2>
        </div>
        <p className="panel-stat">
          {chunks.length === 0 ? "Waiting" : `${used} used · ${chunks.length - used} dropped`}
        </p>
      </header>
      {chunks.length > 0 && (
        <div className="chunk-bars" aria-hidden="true">
          {chunks.map((chunk) => (
            <span
              key={chunk.id}
              className={chunk.used ? "on" : "off"}
              style={{ height: `${Math.max(12, Math.round(chunk.score * 100))}%` }}
              title={`${chunk.title} ${chunk.score.toFixed(2)}`}
            />
          ))}
        </div>
      )}
      <div className="chunk-list">
        {chunks.length === 0 && (
          <p className="empty">Similarity bars appear here after retrieve. Dropped chunks stay visible.</p>
        )}
        {chunks.map((chunk) => (
          <article key={chunk.id} className={chunk.used ? "chunk used" : "chunk dropped"}>
            <div className="chunk-row">
              <h3>{chunk.title}</h3>
              <span className="score">{chunk.score.toFixed(2)}</span>
            </div>
            <p className="chunk-source">
              {chunk.source}
              <span className={chunk.used ? "pill on" : "pill"}>{chunk.used ? "used" : "dropped"}</span>
            </p>
            <div className="score-track">
              <span style={{ width: `${Math.round(chunk.score * 100)}%` }} />
            </div>
            <p className="chunk-text">{chunk.text}</p>
          </article>
        ))}
      </div>
    </section>
  );
}
