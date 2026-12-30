FROM python:3.12-slim
WORKDIR /app
# The registry implementation is Qasida
# (forge_lang/tools_qasida/registry_server.fg) behind a thin
# Python socket transport, so the image needs the forge_lang
# tree and a C compiler to build the handler once (cached in
# QASIDA_CACHE_DIR). It is no longer a single Python file.
RUN apt-get update && apt-get install -y --no-install-recommends gcc \
    && rm -rf /var/lib/apt/lists/*
COPY forge_lang/ /app/forge_lang/
# The server reads PORT, FORGE_REGISTRY_TOKEN and FORGE_REGISTRY_HOST
# from the environment (see forge_lang/registry_server.py), so no
# secrets live in CMD. Render sets PORT itself; Fly uses
# internal_port 8765 (see fly.toml).
# --host 0.0.0.0 is required here: the default bind is loopback
# (127.0.0.1), which is unreachable from outside the container,
# so a containerised server must opt in to listening on all
# interfaces (put HTTPS in front for public use).
ENV PORT=8765 QASIDA_CACHE_DIR=/tmp/qasida-cache
EXPOSE 8765
VOLUME /data
CMD ["python3", "-m", "forge_lang.registry_server", "--dir", "/data", "--host", "0.0.0.0"]
