# Tally. Build from the repository root:
#   docker build -t tally .
FROM python:3.12-slim-bookworm AS build
WORKDIR /src
COPY . ./tally/
RUN pip wheel --no-cache-dir --wheel-dir /wheels ./tally

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels tally && rm -rf /wheels \
 && useradd --uid 10001 --user-group --home-dir /data --create-home app
# DEMO_MODE: fresh data on every start.
ENV DEMO_MODE=1 FORWARDED_ALLOW_IPS=*
USER app
WORKDIR /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)"
CMD ["tally", "serve", "--host", "0.0.0.0", "--port", "8000"]
