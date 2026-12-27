#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "$0")"

DATASET_SIZES=(1000 10000 100000 10000000)

PY_DEP_TRIPLETS=(
  "3.10:1.26.4:3.8.4"
  "3.11:1.26.4:3.8.4"
  "3.12:1.26.4:3.8.4"
  "3.13:2.1.3:3.9.2"
)

DATA_ROOT="$(pwd)/data"
DATASETS_DIR="${DATA_ROOT}/datasets"
mkdir -p "${DATASETS_DIR}"

for triplet in "${PY_DEP_TRIPLETS[@]}"; do
  PY_VERSION="$(cut -d: -f1 <<<"${triplet}")"
  NUMPY_VERSION="$(cut -d: -f2 <<<"${triplet}")"
  MATPLOTLIB_VERSION="$(cut -d: -f3 <<<"${triplet}")"
  IMAGE_TAG="lab4-py${PY_VERSION}"

  echo "Python ${PY_VERSION} | numpy ${NUMPY_VERSION} | matplotlib ${MATPLOTLIB_VERSION}"

  docker build \
    --build-arg PYTHON_VERSION="${PY_VERSION}" \
    --build-arg NUMPY_VERSION="${NUMPY_VERSION}" \
    --build-arg MATPLOTLIB_VERSION="${MATPLOTLIB_VERSION}" \
    -t "${IMAGE_TAG}" \
    .

  for size in "${DATASET_SIZES[@]}"; do
    docker run --rm \
      -v "${DATA_ROOT}:/app/data" \
      "${IMAGE_TAG}" \
      scripts/generate_data.py --num-samples "${size}" --out-dir data/datasets
  done


  for blas_threads in 1 "$(sysctl -n hw.ncpu 2>/dev/null || nproc)"; do
    OUT_DIR="data/results/py${PY_VERSION}/blas${blas_threads}"
    docker run --rm \
      -e OMP_NUM_THREADS="${blas_threads}" \
      -e OPENBLAS_NUM_THREADS="${blas_threads}" \
      -e MKL_NUM_THREADS="${blas_threads}" \
      -v "${DATA_ROOT}:/app/data" \
      "${IMAGE_TAG}" \
      scripts/run_experiments.py --datasets-dir data/datasets --out-dir "${OUT_DIR}"
  done
done

echo "Gotowe. Wyniki w ${DATA_ROOT}/results/<wersja-pythona>/blas<liczba-watkow>/"
