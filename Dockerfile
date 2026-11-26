FROM python:3.13-slim
WORKDIR /workspace
COPY app ./app
COPY web ./web
RUN mkdir /data && chown 65534:65534 /data
USER 65534:65534
ENV PYTHONDONTWRITEBYTECODE=1 RG_HOST=0.0.0.0 RG_DB=/data/research.sqlite3 RG_MODELS=/config/models.json
EXPOSE 8765
CMD ["python", "-m", "app.server"]
