.RECIPEPREFIX := >
COMPOSE ?= docker compose -f compose.yaml -f compose.linux.yaml
LAB = $(COMPOSE) exec -T lab
TEST_EVIDENCE ?= evidence/curveball/acceptance

.PHONY: setup start shell doctor up rebuild validate plan apply status routes policy telemetry audit test test-software benchmark monitor restore-primary recover curveball demo down stop logs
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
validate plan apply status routes policy telemetry audit restore-primary recover:
>$(LAB) python -m terashub $@
test-software:
>$(LAB) pytest -m 'not live' -q --junitxml=$(TEST_EVIDENCE)/software-tests.xml
test: up
>$(COMPOSE) exec -T -e TERASHUB_TEST_EVIDENCE=$(TEST_EVIDENCE) lab pytest -q --junitxml=$(TEST_EVIDENCE)/all-tests.xml
benchmark: up
>$(LAB) python -m terashub.benchmark
monitor: up
>$(LAB) python -m terashub monitor
curveball: up
>$(LAB) python scripts/curveball.py
demo: test
>$(LAB) python scripts/monitor-demo.py
>$(LAB) python -m terashub telemetry
down:
>$(LAB) python -m terashub down
stop:
>$(COMPOSE) stop
logs:
>$(COMPOSE) logs lab
