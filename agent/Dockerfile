# Build context: repo root (CDK passes it). ARM64 for AgentCore Runtime.
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.12-slim
WORKDIR /app
COPY agent/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY src/pokemanager/__init__.py /app/pokemanager/__init__.py
COPY src/pokemanager/agent /app/pokemanager/agent
COPY agent/app.py /app/app.py
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["opentelemetry-instrument", "python", "app.py"]
