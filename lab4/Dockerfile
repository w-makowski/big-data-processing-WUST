ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

ARG NUMPY_VERSION=1.26.4
ARG MATPLOTLIB_VERSION=3.8.4

WORKDIR /app
COPY . /app

RUN pip install --no-cache-dir "numpy==${NUMPY_VERSION}" "matplotlib==${MATPLOTLIB_VERSION}" \
    && pip install --no-cache-dir -e .

ENTRYPOINT ["python3"]
