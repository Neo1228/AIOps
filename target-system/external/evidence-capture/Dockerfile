# syntax=docker/dockerfile:1
FROM mcr.microsoft.com/playwright/python:v1.65.0-noble
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    EVIDENCE_DIR=/evidence
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --disable-pip-version-check .
EXPOSE 8092
CMD ["uvicorn", "evidence_capture.app:app", "--host", "0.0.0.0", "--port", "8092"]
