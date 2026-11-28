FROM python:3.12-slim
WORKDIR /app
COPY forge_lang/registry_server.py /app/registry_server.py
# The server reads PORT, FORGE_REGISTRY_TOKEN and FORGE_REGISTRY_HOST
# from the environment (see forge_lang/registry_server.py), so no
# secrets live in CMD. Render sets PORT itself; Fly uses
# internal_port 8765 (see fly.toml).
# --host 0.0.0.0 is required here: the default bind is loopback
# (127.0.0.1), which is unreachable from outside the container,
# so a containerised server must opt in to listening on all
# interfaces (put HTTPS in front for public use).
ENV PORT=8765
EXPOSE 8765
VOLUME /data
CMD ["python3", "registry_server.py", "--dir", "/data", "--host", "0.0.0.0"]
