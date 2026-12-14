.RECIPEPREFIX := >
COMPOSE ?= docker compose -f compose.yaml -f compose.linux.yaml
LAB = $(COMPOSE) exec -T lab

.PHONY: setup start shell doctor up rebuild validate plan apply status routes policy telemetry audit test test-software benchmark monitor restore-primary demo down stop logs
setup:
>$(COMPOSE) build
start:
>$(COMPOSE) up -d
shell:
>$(COMPOSE) exec lab bash
doctor:
>$(LAB) bash scripts/preflight.sh
up: start
>$(LAB) python -m terashub up
rebuild: start
>$(LAB) python -m terashub rebuild
validate plan apply status routes policy telemetry audit restore-primary:
>$(LAB) python -m terashub $@
test-software:
>$(LAB) pytest -m 'not live' -q --junitxml=evidence/baseline/software-tests.xml
test: up
>$(LAB) pytest -q --junitxml=evidence/baseline/all-tests.xml
benchmark: up
>$(LAB) python -m terashub.benchmark
monitor: up
>$(LAB) python -m terashub monitor
demo: test
>$(LAB) python scripts/monitor-demo.py
>$(LAB) python -m terashub telemetry
down:
>$(LAB) python -m terashub down
stop:
>$(COMPOSE) stop
logs:
>$(COMPOSE) logs lab
