VENV   := $(CURDIR)/.venv
PYTHON := $(VENV)/bin/python
CDK    ?= npx --yes aws-cdk@2

# Where the stack lives. This AWS account allows only Sydney.
REGION ?= ap-southeast-2
export REGION

.PHONY: setup build-lambda build-core build-ai test test-backend test-infra deploy local web web-env web-zip llm-smoke storm-http invariants verify preflight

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

# LLM_MODEL is the model on Groq; left out, it is openai/gpt-oss-120b (GROQ_MODEL in common/topology.py).
# Settings of a deploy, from the command line or the environment. docs/DEPLOY.md explains them.
# One that is left out goes back to its default, so pass the same ones every time.
OUTPUTS := $(CURDIR)/build/outputs.json
setting = $(if $($(1)), -c $(2)='$($(1))')
SETTINGS = $(call setting,WEB_ORIGIN,webOrigin)$(call setting,LLM_PROVIDER,llmProvider)$(call setting,LLM_MODEL,llmModel)$(call setting,AI_AVAILABLE,aiAvailable)$(call setting,ALERT_EMAIL,alertEmail)

deploy: build-lambda
	cd infra && PATH="$(VENV)/bin:$$PATH" $(CDK) deploy --require-approval never --outputs-file $(OUTPUTS)$(SETTINGS)
	@$(PYTHON) scripts/stack_outputs.py show --outputs $(OUTPUTS)

# Point production builds of the web app at the stack that was deployed last from this computer.
web-env:
	@$(PYTHON) scripts/stack_outputs.py web-env --outputs $(OUTPUTS)

# The web app as a file for Amplify's "Deploy without Git". Amplify wants index.html at the top of the zip.
web-zip: web-env
	[ -d web/node_modules ] || npm ci --prefix web
	cd web && npm run build
	rm -f build/web.zip
	cd web/dist && zip -qrX ../../build/web.zip . -x '*.DS_Store'
	@echo "Ready to upload: build/web.zip"

# Dev server on http://localhost:8787 with in-process DynamoDB. Set PORT to change the port.
local:
	cd backend && BLANKETRUN_LOCAL=1 $(PYTHON) -m blanketrun.local.server

# The web app on http://localhost:5173, against `make local` or VITE_API_URL.
web:
	[ -d web/node_modules ] || npm ci --prefix web
	cd web && npm run dev

# One real call to the language model, with your own AWS sign-in: make llm-smoke LLM_PROVIDER=groq (or bedrock).
llm-smoke: export LLM_PROVIDER := $(or $(LLM_PROVIDER),groq)
llm-smoke:
	@$(PYTHON) scripts/llm_smoke.py

# Concurrent claims over HTTP, against `make local` or URL=<ApiUrl>.
storm-http:
	$(PYTHON) scripts/storm_http.py --url $(or $(URL),http://localhost:$(or $(PORT),8787))

# LOCAL=1 checks a session of the running `make local` server instead of the deployed table.
invariants:
	@test -n "$(SID)" || { echo "usage: make invariants SID=<sid>"; exit 2; }
	@$(PYTHON) scripts/invariants.py --sid "$(SID)" $(if $(LOCAL),--url http://localhost:$(or $(PORT),8787))

verify: test

# Before a recording or a deploy: the gate and a production build of the web app, as a green/red list. Never calls AWS.
preflight:
	@mkdir -p build; failed=0; \
	for check in "bash scripts/gate.sh" "npm run build --prefix web"; do \
		if $$check > build/preflight.log 2>&1; then echo "GREEN  $$check"; \
		else echo "RED    $$check"; tail -n 20 build/preflight.log; failed=1; fi; \
	done; exit $$failed
