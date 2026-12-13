.PHONY: up check smoke env application application-check down

up:
	bash setup/install.sh

check:
	bash setup/validate.sh

smoke:
	bash setup/smoke.sh

env:
	bash setup/export-env.sh

application:
	bash application/install.sh

application-check:
	bash application/check.sh

down:
	@test "$(CONFIRM)" = yes || { echo 'Deletion loses all lab data. Run make down CONFIRM=yes.' >&2; exit 1; }
	bash -euc 'source ./setup/common.sh; kind delete cluster --name "$$LAB_CLUSTER"; rm -f "$$KUBECONFIG"'


.PHONY: investigator investigator-check
investigator:
	bash ../investigator-setup/deploy.sh

investigator-check:
	bash -ec 'source setup/common.sh --operator-access; kubectl --context "$$LAB_CONTEXT" -n application exec -i deployment/investigator -c investigator -- python3 - < ../investigator-setup/check-health.py'
