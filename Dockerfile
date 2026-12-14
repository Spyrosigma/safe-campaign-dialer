FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN --mount=type=secret,id=proxy_ca \
    if [ -f /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi && \
    pip install --no-cache-dir -r requirements.txt
COPY --chown=10001:10001 dialler/ dialler/
COPY --chown=10001:10001 tests/ tests/
COPY --chown=10001:10001 examples/ examples/
USER 10001
CMD ["uvicorn","dialler.api:app","--host","0.0.0.0","--port","3000"]
