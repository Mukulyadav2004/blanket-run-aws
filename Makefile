VENV   := $(CURDIR)/.venv
PYTHON := $(VENV)/bin/python
CDK    ?= npx --yes aws-cdk@2
BUILD  := build/core

.PHONY: setup build-lambda test test-backend test-infra deploy local storm-http invariants verify

setup:
	python3.12 -m venv $(VENV)
	$(PYTHON) -m pip install -r backend/requirements-dev.txt

# aws-xray-sdk pulls in botocore; drop it and its helpers so the runtime's matched boto3/botocore pair is used.
build-lambda:
	rm -rf $(BUILD)
	$(PYTHON) -m pip install --quiet --disable-pip-version-check \
		--platform manylinux2014_aarch64 --implementation cp --python-version 3.12 \
		--only-binary=:all: --target $(BUILD) -r backend/requirements.txt
	rm -rf $(BUILD)/botocore* $(BUILD)/urllib3* $(BUILD)/dateutil $(BUILD)/python_dateutil* $(BUILD)/six*
	cp -R backend/blanketrun $(BUILD)/blanketrun
	rm -rf $(BUILD)/blanketrun/local
	find $(BUILD) -name __pycache__ -type d -prune -exec rm -rf {} +

test: test-backend test-infra

test-backend:
	$(PYTHON) -m pytest -q backend/tests

test-infra:
	$(PYTHON) -m pytest -q infra/tests

deploy: build-lambda
	cd infra && PATH="$(VENV)/bin:$$PATH" $(CDK) deploy --require-approval never

# Dev server on http://localhost:8787 with in-process DynamoDB. Set PORT to change the port.
local:
	cd backend && BLANKETRUN_LOCAL=1 $(PYTHON) -m blanketrun.local.server

# Concurrent claims over HTTP, against `make local` or URL=<ApiUrl>.
storm-http:
	$(PYTHON) scripts/storm_http.py --url $(or $(URL),http://localhost:$(or $(PORT),8787))

# LOCAL=1 checks a session of the running `make local` server instead of the deployed table.
invariants:
	@test -n "$(SID)" || { echo "usage: make invariants SID=<sid>"; exit 2; }
	@$(PYTHON) scripts/invariants.py --sid "$(SID)" $(if $(LOCAL),--url http://localhost:$(or $(PORT),8787))

verify: test
