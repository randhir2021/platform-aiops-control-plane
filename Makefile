PYTHON ?= python

.PHONY: lint security test check bootstrap
lint security test:
	$(PYTHON) scripts/check.py $@

check: lint security test

bootstrap:
	bash scripts/bootstrap.sh
