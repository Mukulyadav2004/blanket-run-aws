VENV   := $(CURDIR)/.venv
PYTHON := $(VENV)/bin/python
CDK    ?= npx --yes aws-cdk@2

.PHONY: setup build-lambda build-core build-ai test test-backend test-infra deploy local web storm-http invariants verify

setup:
	python3.12 -m venv $(VENV)
	$(PYTHON) -m pip install -r backend/requirements-dev.txt

PACKAGE_INSTALL = $(PYTHON) -m pip install --quiet --disable-pip-version-check \
	--platform manylinux2014_aarch64 --implementation cp --python-version 3.12 --only-binary=:all:

define copy_code
	cp -R backend/blanketrun $(1)/blanketrun
	rm -rf $(1)/blanketrun/local
	find $(1) -name __pycache__ -type d -prune -exec rm -rf {} +
endef

build-lambda: build-core build-ai

# aws-xray-sdk pulls in botocore; drop it and its helpers so the runtime's matched boto3/botocore pair is used.
build-core:
	rm -rf build/core
	$(PACKAGE_INSTALL) --target build/core -r backend/requirements.txt
	rm -rf $(addprefix build/core/,botocore* urllib3* dateutil python_dateutil* six*)
	$(call copy_code,build/core)

# ReconcilerFn only: Strands and its own boto3.
build-ai:
	rm -rf build/ai
	$(PACKAGE_INSTALL) --target build/ai -r backend/requirements-ai.txt
	$(call copy_code,build/ai)

test: test-backend test-infra

test-backend:
	$(PYTHON) -m pytest -q backend/tests

test-infra:
	$(PYTHON) -m pytest -q infra/tests

# ALERT_EMAIL=<address> subscribes the coordinator. AWS sends a confirmation link first.
deploy: build-lambda
	cd infra && PATH="$(VENV)/bin:$$PATH" $(CDK) deploy --require-approval never $(if $(ALERT_EMAIL),-c alertEmail=$(ALERT_EMAIL))

# Dev server on http://localhost:8787 with in-process DynamoDB. Set PORT to change the port.
local:
	cd backend && BLANKETRUN_LOCAL=1 $(PYTHON) -m blanketrun.local.server

# The web app on http://localhost:5173, against `make local` or VITE_API_URL.
web:
	[ -d web/node_modules ] || npm ci --prefix web
	cd web && npm run dev

# Concurrent claims over HTTP, against `make local` or URL=<ApiUrl>.
storm-http:
	$(PYTHON) scripts/storm_http.py --url $(or $(URL),http://localhost:$(or $(PORT),8787))

# LOCAL=1 checks a session of the running `make local` server instead of the deployed table.
invariants:
	@test -n "$(SID)" || { echo "usage: make invariants SID=<sid>"; exit 2; }
	@$(PYTHON) scripts/invariants.py --sid "$(SID)" $(if $(LOCAL),--url http://localhost:$(or $(PORT),8787))

verify: test
