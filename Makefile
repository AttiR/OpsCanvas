VENV   = venv/bin
PYTHON = PYTHONPATH=.:backend $(VENV)/python
PYTEST = PYTHONPATH=.:backend $(VENV)/pytest
RUFF   = $(VENV)/ruff

.DEFAULT_GOAL := help

help:
	@echo ""
	@echo "  make test      — merge gate: unit + mocked agent evals (no LLM)"
	@echo "  make eval      — LLM quality gate (needs ANTHROPIC_API_KEY)"
	@echo "  make eval-all  — all tests under tests/eval/"
	@echo "  make lint      — ruff check + format"
	@echo "  make fmt       — auto-fix formatting"
	@echo "  make run       — start API on port 8001"
	@echo "  make graph     — visualise LangGraph state machine"
	@echo "  make verify    — confirm all imports resolve"
	@echo ""
	@echo "  CI: make test blocks merge. make eval blocks merge only when"
	@echo "      GitHub repo variable EVAL_GATE_ENFORCED=true."
	@echo ""

test:
	$(PYTEST) tests/ -v --tb=short -m "not eval"

eval:
	$(PYTEST) tests/eval/ -v --tb=short -m "eval"

eval-all:
	$(PYTEST) tests/eval/ -v --tb=short

lint:
	cd backend && ../$(RUFF) check . && ../$(RUFF) format . --check

fmt:
	cd backend && ../$(RUFF) check . --fix && ../$(RUFF) format .

run:
	cd backend && PYTHONPATH=.. uvicorn main:app --reload --port 8001

graph:
	$(PYTHON) backend/app/graph/builder.py --visualise

verify:
	$(PYTHON) -c "import langgraph, langchain_anthropic, tavily, redis, fastapi, anthropic; print('All imports OK')"
