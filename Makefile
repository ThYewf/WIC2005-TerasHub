.RECIPEPREFIX := >

COMPOSE ?= docker compose

.PHONY: setup start shell doctor status logs stop down

setup:
>$(COMPOSE) build

start:
>$(COMPOSE) up -d

shell:
>$(COMPOSE) exec lab bash

doctor:
>$(COMPOSE) exec -T lab bash scripts/preflight.sh

status:
>$(COMPOSE) ps

logs:
>$(COMPOSE) logs lab

stop:
>$(COMPOSE) stop

down:
>$(COMPOSE) down
