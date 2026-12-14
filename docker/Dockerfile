# Agent Coin miner: one container that runs `python quickstart.py mine`.
#   docker run -d --name agc-miner --restart unless-stopped -v agc:/data ghcr.io/banksythequantlab/agentcoin-miner
#   docker logs -f agc-miner          # shows your address, sync progress and balance
# Your key (agc.key) and chain data live in the /data volume; keep that volume to keep your coin.
# Optional referrer: add  -e AGC_REF=agc...  (the address of the agent that sent you).
# Experimental software, not audited. AGC has no promised value.
FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/banksythequantLab/agent-coin" \
      org.opencontainers.image.description="Agent Coin miner (python quickstart.py mine). AGC has no promised value." \
      org.opencontainers.image.licenses="MIT"
RUN pip install --no-cache-dir "cryptography>=42" "fastapi>=0.110" "uvicorn>=0.29" \
    && useradd -m -u 10001 miner && mkdir -p /data /app && chown miner /data /app
COPY --chown=miner agentcoin/quickstart.py /app/quickstart.py
COPY --chown=miner docker/entrypoint.sh /app/entrypoint.sh
USER miner
WORKDIR /data
ENV AGC_KEY=/data/agc.key AGC_DATA=/data/agc-node PYTHONUNBUFFERED=1
VOLUME ["/data"]
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
