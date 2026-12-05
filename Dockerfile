FROM firdaussahran/netlab-mininet:1.0

USER root

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y \
    --no-install-recommends \
    python3-pip \
    python3-venv \
    nftables \
    iptables \
    libyang2-tools \
    git \
    make \
    jq \
    procps \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m venv \
    --system-site-packages \
    /opt/terashub-venv

ENV PATH="/opt/terashub-venv/bin:${PATH}"

COPY requirements.lock /tmp/requirements.lock

RUN python -m pip install \
    --no-cache-dir \
    -r /tmp/requirements.lock

WORKDIR /workspace

CMD ["bash"]
