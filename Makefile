.PHONY: demo test lint down record

demo:
	docker compose up --build

down:
	docker compose down

# Record the four local examples against a reachable Ollama. Never calls Ollama Cloud.
# Overrides: OLLAMA_HOST, RECORD_MODEL, RECORD_EMBED_MODEL, RECORD_HARDWARE, RECORD_OUT
record:
	cd backend && python3 -m app.record

test:
	cd backend && python3 -m ruff check app tests && python3 -m pytest -q
	cd frontend && npm test && npm run lint && npm run build

lint:
	cd backend && python3 -m ruff check app tests
	cd frontend && npm run lint
