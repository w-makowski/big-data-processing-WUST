# Jeden mały obraz dla wszystkich etapów (prepare / worker / merge / server).
# Konkretna wersja obrazu bazowego - bez "latest".
FROM python:3.12.8-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY *.py ./
COPY sample/ ./sample/

# Użytkownik bez uprawnień roota (numeryczny UID -> działa runAsNonRoot w K8s)
RUN useradd --uid 10001 --no-create-home app
USER 10001

# Wersja aplikacji na końcu, żeby budowa 1.0.1 korzystała z cache wcześniejszych warstw
ARG APP_VERSION=1.0.0
ENV APP_VERSION=${APP_VERSION}
LABEL org.opencontainers.image.version=${APP_VERSION}

EXPOSE 8080
CMD ["python", "server.py"]
