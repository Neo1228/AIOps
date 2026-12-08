FROM python:3.13-alpine
WORKDIR /app
COPY alert_sink.py /app/alert_sink.py
EXPOSE 8080
ENTRYPOINT ["python", "/app/alert_sink.py"]
