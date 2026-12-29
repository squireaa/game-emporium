# Runs the website on Google Cloud Run, or anywhere else that takes containers. Cloud Run sets PORT.
FROM python:3.12-slim
WORKDIR /app
COPY server.py copies.py saves.py ./
COPY web ./web
COPY games ./games
ENV HOST=0.0.0.0 PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "server.py", "--workers", "1"]
