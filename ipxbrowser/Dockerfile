# ipxbrowser : moteur d'analyse des configurations IPX800V5 + service HTTP (bibliothèque standard, aucune dépendance)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SERVICE_HOST=0.0.0.0 \
    SERVICE_PORT=8081 \
    IPXBROWSER_DATA_DIR=/app/data

# utilisateur non-root uid 1000 (le bind mount ./data doit lui appartenir : sudo chown -R 1000:1000 data)
RUN groupadd --gid 1000 ipxv5-browser && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin ipxv5-browser \
    && mkdir -p /app/data && chown -R 1000:1000 /app

WORKDIR /app
COPY --chown=1000:1000 ipxbrowser_core ./ipxbrowser_core
USER 1000:1000

EXPOSE 8081
VOLUME ["/app/data"]

# curl n'est pas dans l'image slim : le test de santé utilise Python
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('SERVICE_PORT','8081'), timeout=4)" || exit 1

CMD ["python", "-u", "-m", "ipxbrowser_core.server"]
