# Product

<!-- impeccable:product-schema 1 -->

Assumptions below were inferred from the repository and the maintainer brief. This session had no one to interview. Each inferred fact is marked.

## Platform

web

## Users

Inferred. The primary user is a reviewer sitting with one proposed ledger action: a support operator or a portfolio reader watching the same board. Their job is to see what the agent retrieved, what it wants to write, and to approve, edit, or reject that write before anything is recorded.

## Product Purpose

Telafid is a portfolio demonstration of an approval-gated RAG agent over the fictional Quillharbor policy library. It retrieves policy chunks, proposes one mock ledger action, and stops until a person decides. Success is a reviewer who can tell, from the board alone, what will be written, which policy authorized it, and that nothing was written before they said so.

## Positioning

Inferred. The mechanism a neighboring chat demo cannot copy truthfully is the interrupt: the graph pauses on one proposal, the person can change the payload, and a reject never calls the tool. The corpus and the ledger are fictional. The pause is real.

## Operating Context

Inferred. The board is used at a desk, in a browser, often with no local model daemon. Demo mode replays a recorded trace through the same graph. A live run talks to local Ollama. Ollama Cloud is optional and billed. The five canned requests are SLA credit, account deletion, a refund the policy refuses, a plan upgrade, and a hybrid export whose reasoning is scripted.

## Capabilities and Constraints

- One request, one proposal, one of approve, edit, or reject.
- The graph shows intent, retrieve, grade, reason, propose, the human checkpoint, execute, and respond.
- Retrieved chunks stay visible, including ones the grade step dropped.
- The waterfall shows step latency. The token table shows model, in, out, and a notional cost. Local models cost $0.
- Guardrails can rewrite an ungrounded side effect into a decline before the pause.
- Demo replay must not call Ollama. Recording stays on a local daemon.
- Do not invent customers, prices, or a real ledger. ACME-123 and Quillharbor stay labeled as the demo corpus.

## Brand Commitments

The product name on the board is Telafid. The policy host is Quillharbor. The maintainer rejected the current dark-card look as generic. No logo file, color, or typeface was made binding.

## Evidence on Hand

The runnable board is `frontend/src`. The policy texts live in `backend/app/corpus`. Screenshots of the discarded look are in `docs/before/`. There are no customer quotes, no production metrics, and no brand photography.

## Product Principles

- The decision is the product. Watching the graph is how you get there.
- Say what will be written, in the same words as the button that writes it.
- Provenance stays honest: demo, live, local, and cloud are different facts.
- One proposal at a time. The board does not become a chat.

## Accessibility & Inclusion

Inferred. The board is a mouse-and-keyboard web app. Text must meet WCAG AA contrast. Motion must respect `prefers-reduced-motion`. No product-specific disability requirement was stated.
