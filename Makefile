.PHONY: demo test lint down

demo:
	docker compose up --build

down:
	docker compose down

test:
	cd backend && python3 -m ruff check app tests && python3 -m pytest -q
	cd frontend && npm test && npm run lint && npm run build

lint:
	cd backend && python3 -m ruff check app tests
	cd frontend && npm run lint
