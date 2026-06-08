VENV   = venv/bin
PYTHON = PYTHONPATH=.:backend $(VENV)/python
PYTEST = PYTHONPATH=.:backend $(VENV)/pytest
RUFF   = $(VENV)/ruff

.DEFAULT_GOAL := help

help:
	@echo ""
	@echo "  make test     — run all tests"
	@echo "  make lint     — ruff check + format"
	@echo "  make fmt      — auto-fix formatting"
	@echo "  make run      — start API on port 8001"
	@echo "  make graph    — visualise LangGraph state machine"
	@echo "  make verify   — confirm all imports resolve"
	@echo ""

test:
	$(PYTEST) tests/ -v --tb=short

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
