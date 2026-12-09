UV_CACHE_DIR ?= $(CURDIR)/work/uv-cache
export UV_CACHE_DIR
npm_config_cache ?= $(CURDIR)/work/npm-cache
export npm_config_cache
XDG_CACHE_HOME ?= $(CURDIR)/work/cache
export XDG_CACHE_HOME
.PHONY: setup dev local token token-producer mcp mcp-http demo lint test test-e2e test-integration security down contracts eval
setup:
	uv sync --frozen --all-extras
	uv run python scripts/bootstrap.py
	cd apps/growth-console && npm ci

dev:
	docker compose up --build -d

local:
	uv run python scripts/migrate.py
	uv run uvicorn growth.api:app --host 127.0.0.1 --port 8000 --no-access-log

token:
	uv run python scripts/mint_token.py

token-producer:
	uv run python scripts/mint_token.py --role producer

# MCP server for customer-side agents (ADR-016). stdio needs GROWTH_API_TOKEN;
# HTTP needs GROWTH_MCP_ISSUER_URL (or GROWTH_OIDC_ISSUER).
mcp:
	uv run python -m growth.mcp

mcp-http:
	uv run python -m growth.mcp --transport streamable-http --port 8100

demo:
	uv run python scripts/demo.py

contracts:
	uv run python scripts/export_contracts.py --check

lint: contracts
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src scripts
	cd apps/growth-console && npm run typecheck && npm run lint && node scripts/validate-asyncapi.mjs

test:
	uv run pytest -m 'not integration' -q

test-e2e:
	uv run pytest -m e2e -q

test-integration:
	uv run python scripts/verify_stack.py

# Agent evals (ADR-017): golden and adversarial scenarios, scorecard in evals/results, and a
# gate that fails on any policy-block miss or safety regression. MODELS=live scores the
# configured real profiles; never run that in CI.
MODELS ?= simulated
eval:
	uv run python -m growth.evals --models $(MODELS)

security:
	uv run python scripts/scan_secrets.py
	uv run bandit -r src scripts -q
	uv export --quiet --frozen --all-extras --no-dev --no-emit-project --format requirements-txt -o work-requirements.txt
	uv run pip-audit -r work-requirements.txt --disable-pip
	rm work-requirements.txt
	cd apps/growth-console && npm audit --omit=dev --audit-level=high

down:
	docker compose down

.PHONY: infrastructure
HELM ?= helm
TERRAFORM ?= terraform
infrastructure:
	$(HELM) lint deployment/helm/growth
	mkdir -p work
	$(HELM) template growth deployment/helm/growth > work/rendered.yaml
	uv run python scripts/validate_infrastructure.py work/rendered.yaml
	$(TERRAFORM) -chdir=infrastructure/aws fmt -check
	$(TERRAFORM) -chdir=infrastructure/aws init -backend=false -input=false
	$(TERRAFORM) -chdir=infrastructure/aws validate

# Same checks using pinned official images when Terraform/Helm are not installed locally.
# Behind an inspecting proxy, set TOOL_CA_BUNDLE to the trusted CA bundle path.
.PHONY: infrastructure-docker
infrastructure-docker:
	$(MAKE) infrastructure \
		HELM="scripts/containers/run-tool.sh alpine/helm:3.19.0" \
		TERRAFORM="scripts/containers/run-tool.sh hashicorp/terraform:1.13.4"

# Start a Docker daemon in environments where only the CLI/daemon binaries are installed.
.PHONY: docker-start dev-proxy
docker-start:
	scripts/containers/start-docker.sh

# Full stack behind an inspecting HTTPS proxy: BUILD_CA_BUNDLE=/path/ca.pem make dev-proxy
dev-proxy:
	docker compose -f compose.yaml -f deployment/compose.proxy-build.yaml build
	docker compose up -d --no-build

# Reset the synthetic demo tenant and reseed it (API must be running: make dev or make local).
.PHONY: demo-reset
demo-reset:
	uv run python scripts/demo_reset.py
