.DEFAULT_GOAL := doctor
export PATH := $(CURDIR)/.tools/bin:$(PATH)
.PHONY: deps doctor
deps:
	python3 scripts/deps.py
doctor:
	python3 scripts/lab.py doctor
.PHONY: setup seed backup schedule delete-app restore verify test-errors demo report test record cleanup
setup seed backup schedule delete-app restore verify test-errors demo report:
	python3 scripts/lab.py $@
test:
	python3 -m unittest discover -s tests -v
	@for file in scripts/*.sh; do bash -n "$$file" || exit 1; done
record:
	bash scripts/record.sh
cleanup:
	@kubectl --kubeconfig=.state/config config current-context | grep -Eq '^kind-orders-lab(-dr)?$$'
	@test -s .state/uid && test "$$(kubectl --kubeconfig=.state/config get ns kube-system -o jsonpath='{.metadata.uid}')" = "$$(cat .state/uid)"
	KUBECONFIG="$$PWD/.state/config" kind delete cluster --name "$$(kubectl --kubeconfig=.state/config config current-context | sed 's/^kind-//')"
	mv .state .state-removed-$$(date +%s)

.PHONY: audit
audit:
	python3 scripts/audit.py
