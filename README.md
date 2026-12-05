# WIC2005 — Teras Hub Network

Intent-driven, resilient, multi-tenant programmable network.

## Allocated address blocks

- IPv4: 10.40.0.0/16
- IPv6: fd00:3540::/32

## Development environment

- Base: firdaussahran/netlab-mininet:1.0
- Project image: terashub-lab:0.1
- Python: 3.12
- Container OS: Ubuntu 24.04 LTS
- OVS: kernel datapath, OpenFlow 1.3

Each member runs one independent lab container.

## Linux host setup

    sudo modprobe openvswitch
    export COMPOSE_FILE=compose.yaml:compose.linux.yaml
    make setup
    make start
    make doctor
    make shell

## Docker Desktop setup

Use Linux container mode.

    docker compose build
    docker compose up -d
    docker compose exec lab bash scripts/preflight.sh
    docker compose exec lab bash

All 12 preflight checks must pass.

Run preflight only before initializing the project topology.

## Environment status

Reference Ubuntu VM: PASSED (12/12)
Docker Desktop: Pending compatibility testing

## Team ownership

- Member 1: C1 and C4, integration
- Member 2: C2, network infrastructure
- Member 3: C3, access control and benchmarking
- Member 4: C5 and C6, monitoring and security

## Development rules

- Use the shared Dockerfile and Compose configuration.
- Develop on assigned feature branches.
- Submit changes through pull requests.
- Do not introduce dependencies without approval.
- Follow the shared technical contracts.
- Preserve actual test evidence.
- Never commit credentials.

## Current status

Environment foundation completed.
Network implementation has not started.
