# pi-demo — drive pi (the TypeScript coding agent) from Python
#
# Common targets:
#   make install                 # full environment (node deps, python venv, .pi, MCP, pi packages)
#   make run PROMPT="..."        # one-shot prompt
#   make chat                    # interactive REPL
#   make doctor                  # environment check
#
# Layout:
#   .pi/                         = agent dir (PI_CODING_AGENT_DIR)
#                                  settings, credentials, model store, MCP, extensions,
#                                  skills, agents, packages and sessions all live here
#   python-packages/             = Python modules (flat, no nested package)
#   main.py                      = outermost entry point
#
# Because .pi is the agent dir, extensions and mcp.json count as user-level resources
# and are loaded without project trust.

SHELL := /bin/bash
.DEFAULT_GOAL := help

ROOT        := $(CURDIR)
PI_DIR      := $(ROOT)/.pi
PY_PKG_DIR  := $(ROOT)/python-packages
VENV        := $(ROOT)/.venv
PYTHON      := $(VENV)/bin/python
PI          ?= pi
PI_PACKAGES := npm:pi-subagents

.PHONY: help install check-node check-uv check-pi node python agent-dir config extension run chat doctor clean

# ---------------------------------------------------------------- help

help: ## List all targets
	@echo "pi-demo make targets:"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "Example: make run PROMPT=\"list the files in this directory\""

# ---------------------------------------------------------------- install

install: check-node node check-uv python agent-dir config extension ## Install everything (idempotent)
	@echo ""
	@echo "Done. Next:"
	@echo "   make doctor"
	@echo "   make run PROMPT=\"use bash to list this directory, then summarise in one sentence\""

check-node: ## Check Node.js (pi needs >=22.19)
	@command -v node >/dev/null 2>&1 || { \
		echo "FAIL node not found"; \
		echo "  macOS: brew install node"; \
		echo "  or install official pi (bundles node): curl -fsSL https://pi.dev/install.sh | sh"; \
		exit 1; }
	@node -e 'const v=process.versions.node.split(".").map(Number); const [a,b]=v; if(a<22||(a===22&&b<19)){console.error("FAIL node "+process.versions.node+" is too old, need >=22.19");process.exit(1)}; console.log("OK   node "+process.versions.node)'

check-uv: ## Check uv (manages the Python environment)
	@command -v uv >/dev/null 2>&1 || { \
		echo "FAIL uv not found"; \
		echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"; \
		exit 1; }
	@echo "OK   uv $$(uv --version | cut -d' ' -f2)"

check-pi: ## Check the pi CLI
	@command -v $(PI) >/dev/null 2>&1 || { \
		echo "FAIL pi not found"; \
		echo "  curl -fsSL https://pi.dev/install.sh | sh"; \
		exit 1; }
	@echo "OK   pi $$($(PI) --version 2>/dev/null || echo '(version unknown)')"

node: check-node ## Install JS dependencies (optional TypeScript SDK)
	@npm install --no-audit --no-fund --loglevel=error
	@echo "OK   npm dependencies ready"

python: check-uv ## Create .venv and install Python dependencies (mcp)
	@uv sync --quiet
	@$(PYTHON) -c "import mcp,sys;from importlib.metadata import version;print('OK   python '+sys.version.split()[0]+' / mcp '+version('mcp'))"

agent-dir: ## Prepare .pi as the agent dir: subdirectories, seed auth.json / models-store.json
	@mkdir -p $(PI_DIR)/extensions $(PI_DIR)/skills $(PI_DIR)/agents $(PI_DIR)/sessions
	@if [ -f $(PI_DIR)/auth.json ]; then \
		echo "SKIP .pi/auth.json already exists"; \
	elif [ -f $$HOME/.pi/agent/auth.json ]; then \
		cp $$HOME/.pi/agent/auth.json $(PI_DIR)/auth.json && chmod 600 $(PI_DIR)/auth.json; \
		echo "OK   seeded .pi/auth.json from ~/.pi/agent"; \
	else \
		echo "WARN no ~/.pi/agent/auth.json: run /login inside pi, or write $(PI_DIR)/auth.json by hand"; \
	fi
	@if [ -f $(PI_DIR)/models-store.json ]; then \
		echo "SKIP .pi/models-store.json already exists"; \
	elif [ -f $$HOME/.pi/agent/models-store.json ]; then \
		cp $$HOME/.pi/agent/models-store.json $(PI_DIR)/models-store.json; \
		echo "OK   seeded .pi/models-store.json"; \
	fi
	@if [ -f $(PI_DIR)/settings.json ]; then \
		echo "SKIP .pi/settings.json already exists"; \
	else \
		printf '{\n  "$$schema": "https://pi.dev/schemas/settings.schema.json"\n}\n' > $(PI_DIR)/settings.json; \
		echo "OK   wrote .pi/settings.json"; \
	fi

config: python ## Generate .pi/mcp.json with absolute paths
	@printf '%s\n' \
		'{' \
		'  "mcpServers": {' \
		'    "pydemo": {' \
		'      "command": "$(PYTHON)",' \
		'      "args": ["$(PY_PKG_DIR)/mcp_server.py"],' \
		'      "exposure": "direct",' \
		'      "description": "Python tools: text statistics and in-process memory"' \
		'    }' \
		'  }' \
		'}' > $(PI_DIR)/mcp.json
	@echo "OK   wrote $(PI_DIR)/mcp.json"

extension: check-pi ## Install pi extension packages into .pi/npm/
	@PI_CODING_AGENT_DIR=$(PI_DIR) $(PI) install $(PI_PACKAGES) 2>&1 | tail -3

# ---------------------------------------------------------------- usage

run: ## Run once: make run PROMPT="..."
	@test -x $(PYTHON) || { echo "FAIL run make install first"; exit 1; }
	@$(PYTHON) main.py $(PROMPT)

chat: ## Interactive REPL
	@test -x $(PYTHON) || { echo "FAIL run make install first"; exit 1; }
	@$(PYTHON) main.py --repl

doctor: ## Print environment and config status (starts one RPC, no model call)
	@echo "node        : $$(node --version 2>/dev/null || echo 'missing')"
	@echo "pi          : $$($(PI) --version 2>/dev/null || echo 'missing')"
	@echo "uv          : $$(uv --version 2>/dev/null || echo 'missing')"
	@echo ""
	@test -x $(PYTHON) && PYTHONPATH=$(PY_PKG_DIR) $(PYTHON) -m doctor || echo "FAIL run make install first"

# ---------------------------------------------------------------- cleanup

clean: ## Remove caches and session state (keeps the environment)
	@find . -name __pycache__ -type d -not -path './node_modules/*' -not -path './.venv/*' -exec rm -rf {} + 2>/dev/null || true
	@rm -rf $(PI_DIR)/sessions $(PI_DIR)/pi-subagents $(PI_DIR)/missions 2>/dev/null || true
	@echo "OK   cleared __pycache__ and session state"
