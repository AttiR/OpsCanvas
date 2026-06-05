PYTHON = PYTHONPATH=.:backend python
PYTEST = PYTHONPATH=.:backend pytest

.DEFAULT_GOAL := help

help:
	@echo ""
	@echo "  make test     — run all tests (zero LLM calls)"
	@echo "  make lint     — ruff check + format check"
	@echo "  make fmt      — auto-fix formatting"
	@echo "  make run      — start API on port 8001"
	@echo "  make graph    — visualise LangGraph state machine"
	@echo "  make verify   — confirm all imports resolve"
	@echo ""

test:
	$(PYTEST) tests/ -v --tb=short

lint:
	cd backend && ruff check . && ruff format . --check

fmt:
	cd backend && ruff check . --fix && ruff format .

run:
	cd backend && PYTHONPATH=.. uvicorn main:app --reload --port 8001

graph:
	$(PYTHON) backend/app/graph/builder.py --visualise

verify:
	$(PYTHON) -c "
import langgraph, langchain_anthropic, tavily, redis, fastapi, anthropic
from langgraph.graph import StateGraph
print('All imports OK')
print(f'  LangGraph:  {langgraph.__version__}')
print(f'  FastAPI:    {fastapi.__version__}')
print(f'  Anthropic:  {anthropic.__version__}')
"
