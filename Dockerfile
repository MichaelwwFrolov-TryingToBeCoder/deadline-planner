FROM python:3.12-slim

WORKDIR /app
ENV PLANNER_BIND=0.0.0.0 \
    PLANNER_DB=/data/planner.sqlite3 \
    PYTHONUNBUFFERED=1

RUN mkdir -p /data && chown 10001:10001 /data
COPY planner.py .
COPY static ./static
USER 10001:10001

EXPOSE 8000
CMD ["python", "planner.py"]
