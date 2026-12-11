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

.PHONY: gitops-prepare gitops-build gitops-install gitops-smoke gitops-dashboard
gitops-prepare:
	$(PYTHON) -m scripts.gitops_prepare

gitops-build:
	$(PYTHON) -m scripts.gitops_local --build

gitops-install:
	$(PYTHON) -m scripts.gitops_local

gitops-smoke:
	$(PYTHON) -m scripts.gitops_smoke

gitops-dashboard:
	KUBECONFIG=".cache/local/kubeconfig" argocd --core --kube-context kind-platform-aiops-task02 admin dashboard --namespace argocd --address 127.0.0.1 --port 8080

.PHONY: eval-prepare eval eval-cleanup
eval-prepare:
	$(PYTHON) -m scripts.eval_local --prepare

eval:
	$(PYTHON) -m scripts.eval_local

eval-cleanup:
	$(PYTHON) -m scripts.eval_local --cleanup

.PHONY: idp-prepare idp-images idp-render idp-smoke idp-reap
idp-prepare:
	$(PYTHON) -m scripts.idp_prepare

idp-images:
	$(PYTHON) -m scripts.idp_images

idp-render:
	$(PYTHON) -m scripts.idp_render

idp-smoke:
	$(PYTHON) -m scripts.idp_smoke

idp-reap:
	$(PYTHON) -m scripts.preview

.PHONY: finops-prepare finops-images finops-smoke
finops-prepare:
	$(PYTHON) -m scripts.finops_prepare

finops-images:
	$(PYTHON) -m scripts.finops_images

finops-smoke:
	$(PYTHON) -m scripts.finops_local
