# Telafid — a RAG agent that stops for approval

A small-model agent reads a fictional policy library, proposes one ledger action, and **stops** until a person approves, edits, or rejects it. The interface is a run dashboard: the graph lights up as the agent moves, retrieved chunks show their scores, a waterfall shows latency, and the token panel prices only the calls that would actually be billed.

Quillharbor, the documentation host in the corpus, is invented. Every workspace, incident, and dollar amount is fiction.

![Demo run](docs/demo.gif)

The clip is demo mode: recorded traces, local small models, no API key, and no call to Ollama. The agent proposes a $40 SLA credit for workspace ACME-123 and waits. Approving writes a mock ledger line and nothing else.

## What the dashboard shows

| | |
| --- | --- |
| Idle | ![Idle](docs/screenshots/01-idle.png) |
| Running | ![Running](docs/screenshots/02-running.png) |
| Waiting for approval | ![Approval](docs/screenshots/03-approval.png) |
| Recorded | ![Complete](docs/screenshots/04-complete.png) |
| Optional hybrid trace | ![Hybrid](docs/screenshots/05-hybrid.png) |

The hybrid trace is scripted. It is the only example that names a cloud model (`gpt-oss:20b` on the reason node). Playing it does not call Ollama Cloud and does not bill you. The dollar figure is a notional cost from the rates in your environment. Embeddings in that trace stay on local `nomic-embed-text`. `make record` does not replace it.

## Architecture

```mermaid
flowchart LR
  request[Request] --> classify[Classify]
  classify --> retrieve[Retrieve]
  retrieve --> grade[Grade]
  grade --> reason[Reason]
  reason --> propose[Propose]
  propose --> approval[Approval]
  approval -->|approve or edit| execute[Execute mock tool]
  approval -->|reject| respond[Respond]
  execute --> respond
```

```mermaid
flowchart LR
  browser[Dashboard] -->|SSE| api[FastAPI]
  api --> graph[LangGraph checkpoint]
  graph --> store[Policy chunks]
  graph --> local[Local Ollama]
  graph -. optional, billed .-> cloud[Ollama Cloud]
```

Approve and edit resume the same graph from the checkpoint. Reject skips the tool. The mock ledger reference is a hash of the payload. Nothing here talks to a payment provider.

## Quickstart

Demo mode is the default in Compose, so the dashboard runs with no Ollama daemon and no API key.

```bash
docker compose up --build
# or
make demo
```

Open [http://localhost:8080](http://localhost:8080). Pick **SLA credit**, press Run, then Approve, edit the amount, or Reject with a reason.

### Local development

```bash
cd backend
python3 -m pip install -r requirements-dev.txt
DEMO_MODE=1 DEMO_PACE=1 python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

cd frontend
npm ci
npm run dev
```

The Vite server is [http://127.0.0.1:5173](http://127.0.0.1:5173) and proxies `/api` to port 8000.

The board is a daylight review desk: Public Sans, a magenta correction line on the value you are about to write, and the checkpoint taking the first column while a decision is open. The discarded dark-card screens are in `docs/before/`.

Agent workflows from [pstack](https://github.com/cursor/plugins/tree/main/pstack) 0.15.48 (MIT, Lauren Tan, commit in `.cursor/skills/PSTACK_VERSION`) and [Impeccable](https://github.com/pbakaus/impeccable) 4.12.0 (Apache-2.0, Paul Bakaus, commit in `.cursor/skills/IMPECCABLE_VERSION`) live under `.cursor/skills/`. `/setup-pstack` still writes each developer's model choices to `~/.cursor/rules/pstack-models.mdc`, which is not part of this repo.

`DEMO_MODE=auto` (the default outside Compose) probes `GET $OLLAMA_HOST/api/tags`. If that fails, the process serves the recorded traces. `DEMO_MODE=1` forces the replay and does not probe, even when `OLLAMA_HOST` points at `ollama.com`. `DEMO_MODE=0` forces a live run and fails with a clear error when Ollama is down.

## Models

Every node defaults to a **local** Ollama model.

| Role | Default |
| --- | --- |
| classify, grade, reason, propose, respond | `qwen3:4b` on `OLLAMA_HOST` (default `http://localhost:11434`) |
| embeddings | `nomic-embed-text`, local only |

Other local SLMs the traces and the config list call out: `llama3.2:3b`, `gemma3:4b`, `phi4-mini`, `granite3.2:2b`. Pull the ones you want with `ollama pull`.

```bash
ollama pull qwen3:4b
ollama pull nomic-embed-text
```

### Ollama Cloud is optional and billed

Ollama Cloud has no free allowance. It is pay-as-you-go per token. Its catalog has no classic small language models and no embedding models. Names you can send there include `gpt-oss:20b`, `gemma4:31b`, `glm-5.3-flash`, and `minimax-m3.1-flash`.

Leave every provider on `local` unless you mean to spend money. To put only the reasoning node on Cloud, and keep embeddings local:

```bash
export OLLAMA_API_KEY=your-key
export NODE_REASON_MODEL=gpt-oss:20b
export NODE_REASON_PROVIDER=cloud
```

The client calls the native API at `https://ollama.com/api` with `Authorization: Bearer $OLLAMA_API_KEY`. The same key works against the OpenAI-compatible base `https://ollama.com/v1`. This repo stays on the native API so prompt and completion token counts are available. Cloud models do not receive `format: json` (Cloud has no structured outputs); local classify, grade, and propose do.

A signed-in local Ollama can also run a Cloud model by name, for example `NODE_REASON_MODEL=gpt-oss:20b:cloud` with `NODE_REASON_PROVIDER=local`. The daemon routes that name, and Ollama still bills it. The dashboard treats a cloud tag as billed after trimming and case folding, including a `-cloud` tag such as `gpt-oss:20b-cloud`. Embeddings refuse both `EMBED_PROVIDER=cloud` and a cloud embedding name, because Cloud has no embedding models.

Local models display as **$0.00**. A cloud or `:cloud` model shows a notional cost from `CLOUD_PRICE_INPUT_PER_MTOK` and `CLOUD_PRICE_OUTPUT_PER_MTOK` (defaults `0.10` and `0.40` USD per million tokens). Those defaults are placeholders so the meter has a rate. They are not Ollama's prices. Set them from your own invoice. Demo playback of the hybrid trace uses the same formula and does not contact the network.

## Record real traces (WSL2 + GPU)

`make record` replaces the four local demo examples with runs from your Ollama daemon. It checks that the daemon answers `GET $OLLAMA_HOST/api/tags`, pulls `qwen3:4b` and `nomic-embed-text` when they are missing, runs each example through the real graph, and resolves the checkpoint itself: SLA credit and the plan upgrade are approved, account deletion is edited (grace days move to 45), and the refund is rejected. The JSON is written to `backend/app/data/recorded_traces.json`. Demo mode then replays those texts. Each trace is marked `recorded from real local runs`, with the UTC date, a hardware note, and the digests of the local tags from `/api/tags`. A `:cloud` tag that shares the name, such as `qwen3:4b:cloud`, is not that model and is not stored in its place.

Recording is local only. It refuses `ollama.com`, including a host whose dot is a Unicode lookalike that httpx folds back to that name, and it refuses a cloud model name (`:cloud` in any case, with surrounding space, or a `-cloud` tag). The hybrid export stays the scripted example, labeled as such, so the dashboard can still show a notional cloud line without a billed call. Playback still stops at the approval panel. The stored decision only records which variant was exercised.

```bash
make record
# same thing, with overrides
cd backend
OLLAMA_HOST=http://127.0.0.1:11434 \
RECORD_MODEL=qwen3:4b \
RECORD_EMBED_MODEL=nomic-embed-text \
RECORD_HARDWARE="WSL2 Ubuntu, NVIDIA RTX 4090" \
python3 -m app.record
```

`RECORD_MODEL` and `RECORD_EMBED_MODEL` override the pulled models. `RECORD_OUT` changes the output path.

Ollama inside WSL uses `OLLAMA_HOST=http://127.0.0.1:11434`. If Ollama is the Windows app, try that same address first (WSL localhost forwarding). When it does not answer, set `OLLAMA_HOST` to `http://<nameserver>:11434`, using the nameserver from `/etc/resolv.conf`, and on Windows set `OLLAMA_HOST=0.0.0.0:11434` before restarting Ollama so the Windows listener is reachable from WSL.

The recorder is a CPU client. The GPU belongs to the Ollama process. To run that process in Docker on WSL2, install the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), then:

```bash
docker compose -f docker-compose.gpu.yml up -d
OLLAMA_HOST=http://127.0.0.1:11434 make record
```

Commit `recorded_traces.json` when you want the published demo to play those runs. Until that file exists, demo mode keeps the hand-written local traces.

## Configuration

Copy `.env.example` if you want a file. Compose reads the variables from the shell and does not require that file. The API never returns `OLLAMA_API_KEY`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DEMO_MODE` | `auto` | `auto`, `1`, or `0` |
| `DEMO_PACE` | `1` | Multiplier on recorded step delays. Tests use `0` |
| `OLLAMA_HOST` | `http://localhost:11434` | Local daemon. Compose uses `http://host.docker.internal:11434` |
| `OLLAMA_CLOUD_HOST` | `https://ollama.com` | Paid Cloud host |
| `OLLAMA_API_KEY` | empty | Required only for `provider=cloud` |
| `NODE_CLASSIFY_MODEL` | `qwen3:4b` | Same pattern for `GRADE`, `REASON`, `PROPOSE`, `RESPOND` |
| `NODE_CLASSIFY_PROVIDER` | `local` | `local` or `cloud` |
| `EMBED_MODEL` | `nomic-embed-text` | Must stay a local embedding model |
| `EMBED_PROVIDER` | `local` | `cloud` is rejected |
| `CLOUD_PRICE_INPUT_PER_MTOK` | `0.10` | Notional USD per 1M input tokens, cloud only |
| `CLOUD_PRICE_OUTPUT_PER_MTOK` | `0.40` | Notional USD per 1M output tokens, cloud only |
| `OLLAMA_NUM_CTX` | `4096` | Context window sent to local chat |
| `OLLAMA_TIMEOUT_S` | `180` | HTTP timeout for a model call |
| `APPROVAL_TIMEOUT_S` | `3600` | How long a run waits at the checkpoint |
| `RECORD_MODEL` | `qwen3:4b` | Chat model for `make record`. Local only |
| `RECORD_EMBED_MODEL` | `nomic-embed-text` | Embedding model for `make record` |
| `RECORD_HARDWARE` | auto | Hardware note stored on recorded traces |
| `RECORD_OUT` | `backend/app/data/recorded_traces.json` | Where `make record` writes |

## Guardrails

Side-effecting tools (`issue_sla_credit`, `issue_refund`, `schedule_account_deletion`, `change_plan`, `create_export`) cannot run until the checkpoint returns approve or edit.

Before the pause, the proposal is checked:

- The tool is on the allowlist, and the payload matches that tool's schema (ranges, workspace ids, dates). An edited payload that fails the schema returns HTTP 422 and the run stays paused.
- A side-effecting tool must cite the policy that authorizes it (`issue_sla_credit` needs `sla-credits`, and the same idea for refunds, deletion, plan changes, and export). Citations have to be a subset of the chunks the grade node kept.
- A side effect that is missing that document is rewritten into `decline_request` before the human sees it.

Approve sends the proposed payload. Edit sends the form. Reject requires a reason of at least three characters and never calls the tool.

## Corpus

Sixteen short Quillharbor policies live in `backend/app/data/policies/`. The scenario date is 20 April 2026, so the SLA math does not drift: 144 minutes down on 12 March, Business fee 400 USD, band 10 percent, credit 40 USD, claim still inside 60 days. The five recorded requests cover that credit, an account deletion, a refund that is outside the window, a plan upgrade, and the hybrid export.

Live retrieval embeds the corpus with `nomic-embed-text` and ranks by cosine similarity. If the embedding call fails, the run falls back to a local TF-IDF index and says so. Demo examples replay the recorded chunks. Any other text in demo mode uses TF-IDF plus a keyword proposal, and still stops at the real checkpoint.

## Tests

```bash
cd backend && python3 -m ruff check app tests && python3 -m pytest -q
cd frontend && npm test && npm run lint && npm run build
```

GitHub Actions runs the same lint and test steps. The graph tests use a fake model. They cover the pause, approve, edit, reject, the grounding rewrite, Cloud versus local request shape, and the hybrid cost line.

## Security

There is no authentication. Bind the API to localhost. Do not expose it on the internet with `OLLAMA_API_KEY` set: anyone who can hit `/api/runs` can spend that key. The key is read from the environment, is not written to logs, and is not included in `/api/config`.
