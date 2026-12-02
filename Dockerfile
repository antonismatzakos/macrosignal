# Self-hosted MacroSignal dashboard (alternative to Streamlit Community Cloud).
#   docker build -t macrosignal .
#   docker run -p 8501:8501 -e FRED_API_KEY=... -e MACROSIGNAL_VINTAGES=1 -v macrosignal-data:/data macrosignal
FROM python:3.12-slim

# libgomp1: OpenMP runtime needed by LightGBM wheels
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MACROSIGNAL_DATA_DIR=/data \
    MACROSIGNAL_VINTAGES=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY config ./config
COPY app ./app
COPY docs ./docs
COPY .streamlit ./.streamlit
RUN pip install --no-deps -e . \
    && useradd --create-home --uid 10001 macrosignal \
    && mkdir -p /data && chown macrosignal /data

USER macrosignal
VOLUME ["/data"]
EXPOSE 8501
HEALTHCHECK --interval=60s --timeout=5s --start-period=180s \
    CMD curl -fsS http://localhost:8501/_stcore/health || exit 1
CMD ["streamlit", "run", "app/streamlit_app.py", "--server.port=8501", "--server.address=0.0.0.0"]
