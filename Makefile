PYTHON ?= .venv/bin/python

.PHONY: help install test check serve ingest mcp source

help:
	@printf '%s\n' \
	  'make install  Install the locked dependencies into an existing .venv' \
	  'make test     Run offline regression tests' \
	  'make check    Check dependencies, repository rules, and offline tests' \
	  'make serve    Start the API on 127.0.0.1:8000 with one worker' \
	  'make ingest   Index the bundled knowledge (downloads the model on first use)' \
	  'make mcp      Discover and call the local retrieval MCP tool' \
	  'make source   Refresh the locally ignored source learning snapshot'

install:
	$(PYTHON) -m pip install -r requirements.lock.txt

test:
	HF_HUB_OFFLINE=1 PYTHON_DOTENV_DISABLED=1 $(PYTHON) -m unittest discover -v

check:
	$(PYTHON) -m pip check
	$(PYTHON) scripts/check_repository.py
	HF_HUB_OFFLINE=1 PYTHON_DOTENV_DISABLED=1 $(PYTHON) -m unittest discover -v

serve:
	HF_HUB_OFFLINE=1 $(PYTHON) -m uvicorn service.api:app --host 127.0.0.1 --port 8000 --workers 1

ingest:
	$(PYTHON) -m rag.ingest

mcp:
	HF_HUB_OFFLINE=1 $(PYTHON) -m mcp_demo.client

source:
	$(PYTHON) scripts/build_day7_source.py
