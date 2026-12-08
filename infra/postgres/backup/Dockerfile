FROM python:3.13-alpine
WORKDIR /app
COPY status_exporter.py /app/status_exporter.py
EXPOSE 9188
ENTRYPOINT ["python", "/app/status_exporter.py"]
