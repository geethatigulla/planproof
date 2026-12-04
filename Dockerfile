FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY planproof ./planproof
COPY tests ./tests
COPY examples ./examples
COPY samples ./samples
COPY README.md LICENSE pyproject.toml ./

# Default: the full offline pipeline (no API key needed).
#   docker run --rm -v "$PWD/out:/app/out" planproof
# Your own images, label-free:
#   docker run --rm -e GEMINI_API_KEY -v "$PWD/my_plans:/data" -v "$PWD/out:/app/out" planproof \
#       python -m planproof check /data --out /app/out/check
CMD ["python", "-m", "planproof", "demo", "--out", "/app/out/demo"]
