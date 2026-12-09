PYTHON ?= python

.PHONY: lint security test check bootstrap prepare-local up-local down-local smoke-local security-image-local llm-smoke rca-smoke
lint security test:
	$(PYTHON) scripts/check.py $@

check: lint security test

bootstrap:
	bash scripts/bootstrap.sh

prepare-local:
	PYTHON="$(PYTHON)" bash scripts/local.sh prepare

up-local:
	PYTHON="$(PYTHON)" bash scripts/local.sh up

down-local:
	PYTHON="$(PYTHON)" bash scripts/local.sh down

smoke-local:
	$(PYTHON) -m scripts.smoke

security-image-local:
	$(PYTHON) scripts/check.py image

llm-smoke:
	$(PYTHON) -m scripts.llm_smoke

rca-smoke:
	$(PYTHON) -m scripts.rca_smoke
