.PHONY: dev dev-metrics prod down logs logs-dev test

dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml watch

dev-metrics:
	METRICS_ENABLED=true docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile metrics watch

prod:
	-docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile metrics pull --ignore-buildable
	docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile metrics up -d --build

down:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.dev.yml --profile metrics down

logs:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile metrics logs -f

logs-dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile metrics logs -f

DOCKER ?= docker
.PHONY: test-all test-web
test-all: test test-web

test-web:
	cd web && npm ci && node --test && npm run build

test:
	$(DOCKER) compose -f docker-compose.test.yml --profile test run --build --rm test


PYTHON ?= python3
export FEATURE
.PHONY: context check
context:
	@$(PYTHON) -m tools.feature context "$$FEATURE"

check:
	@$(PYTHON) -m tools.feature check "$$FEATURE"
