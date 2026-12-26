.RECIPEPREFIX := >
COMPOSE ?= docker compose -f compose.yaml -f compose.linux.yaml
LAB = $(COMPOSE) exec -T lab
TEST_EVIDENCE ?= runtime/acceptance

.PHONY: setup start shell doctor up rebuild validate plan apply status routes policy telemetry audit test test-software benchmark monitor restore-primary recover curveball curveball-demo curveball-verbose curveball-start dashboard security-demo demo down stop logs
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
curveball-start:
>@$(COMPOSE) up -d
curveball: curveball-start
>@$(LAB) python scripts/curveball.py
curveball-demo: curveball-start
>@$(COMPOSE) exec lab python scripts/curveball.py --interactive
curveball-verbose: curveball-start
>@$(LAB) python scripts/curveball.py --verbose
dashboard:
>@$(COMPOSE) exec lab python -m terashub.dashboard
security-demo: up
>@$(LAB) python scripts/security-demo.py
demo: test
>$(LAB) python scripts/monitor-demo.py
>$(LAB) python -m terashub telemetry
down:
>$(LAB) python -m terashub down
stop:
>$(COMPOSE) stop
logs:
>$(COMPOSE) logs lab
