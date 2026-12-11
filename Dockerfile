# Stage 1: Base (dependencies and shared)
FROM python:3.12-slim AS base

# Set workdir
WORKDIR /app
COPY core/ ./core/
COPY requirements.txt .
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/*
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh \
    && chmod 755 /usr/local/bin/docker-entrypoint.sh
ENV PYTHONPATH=/app
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]

# Stage 2: worker
FROM base AS worker-stage
COPY worker/ ./worker/

# Run the app
CMD ["python", "-u", "-m", "worker.main"]

# Stage 3: web
FROM base AS web-stage
COPY worker/parsers/ ./worker/parsers/
COPY web/ ./web/

CMD [ "uvicorn", "web.app:app", "--host", "0.0.0.0", "--port", "8000" ]