# MCP Server latency lab. All targets are copy/paste runnable from this directory.

SHELL := /bin/bash
PY    := .venv/bin/python

.DEFAULT_GOAL := help
.PHONY: help venv test seed bench run topology-render topology-up topology-down topology-logs topology-matrix analysis clean

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

venv: ## Create .venv and install Python dependencies
	python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

test: ## Run the offline unit tests
	$(PY) -m pytest tests -v

seed: ## Seed Atlas with the synthetic dataset (requires .env)
	$(PY) scripts/seed_atlas.py

bench: ## Run the stdio benchmark (MODES="driver_warm,mcp_warm_stdio,mcp_cold")
	$(PY) -m bench run --modes "$(MODES)"

run: ## Run the Streamlit UI
	.venv/bin/streamlit run app/main.py

topology-render: ## Render topology config: PROXY_MODE=round_robin MCP_REPLICAS=2
	./scripts/render_topology.sh $(PROXY_MODE) $(MCP_REPLICAS)

topology-up: ## Start the proxy + replicas (PROXY_MODE, MCP_REPLICAS, NET_DELAY_MS)
	./topology/gen_tls.sh
	./scripts/render_topology.sh $(or $(PROXY_MODE),round_robin) $(or $(MCP_REPLICAS),2)
	docker compose --env-file .env -f topology/docker-compose.yml up -d --build
	@# nginx.conf is bind-mounted; pick up a re-rendered config without a full recreate
	docker compose --env-file .env -f topology/docker-compose.yml restart proxy

topology-down: ## Stop and remove the topology containers
	@test -f topology/docker-compose.yml || ./scripts/render_topology.sh round_robin 2 >/dev/null
	docker compose --env-file .env -f topology/docker-compose.yml down -v --remove-orphans

topology-logs: ## Merge replica + proxy logs with timestamps into topology/logs/
	@mkdir -p topology/logs
	docker compose --env-file .env -f topology/docker-compose.yml logs --timestamps > topology/logs/merged.log
	@echo "Wrote topology/logs/merged.log"

topology-matrix: ## Run the scripted experiment matrix (scripts/run_topology_matrix.sh)
	./scripts/run_topology_matrix.sh

analysis: ## Correlate logs into a timeline (LOG=topology/logs/merged.log PLOG=topology/logs/proxy.jsonl)
	$(PY) analysis/parse_logs.py $(LOG) $(PLOG)

clean: ## Remove local results, logs, and rendered topology config
	$(PY) scripts/cleanup_demo.py --confirm
