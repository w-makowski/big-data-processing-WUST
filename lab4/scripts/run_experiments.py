"""Script for time measurement experiments on linear regression models."""
import argparse
import glob
import json
import os
import pickle
import time
from typing import Callable
from typing import Dict
from typing import List
from typing import Tuple

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

import lr

NUM_REPEATS = 3
WORKER_COUNTS = [1, 2, 4, 8]


def get_args() -> argparse.Namespace:
    """Parses script arguments."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--datasets-dir",
        required=True,
        help="Name of directory with generated datasets",
        type=str,
    )
    parser.add_argument(
        "--out-dir",
        default="data",
        help="Directory to save measurement results (JSON) and plots (PNG)",
        type=str,
    )

    return parser.parse_args()


def load_datasets(datasets_dir: str) -> List[Tuple[str, List[float], List[float]]]:
    """Reads every *.pkl dataset (produced by generate_data.py) from a directory."""
    datasets = []
    for path in sorted(glob.glob(os.path.join(datasets_dir, "*.pkl"))):
        with open(path, "rb") as f:
            X, y = pickle.load(f)
        name = os.path.splitext(os.path.basename(path))[0]
        datasets.append((name, X, y))
    return datasets


def measure_time(
    model_factory: Callable[[], "lr.base.LinearRegression"],
    X: List[float],
    y: List[float],
    num_repeats: int = NUM_REPEATS,
) -> List[float]:
    """Fits a freshly created model `num_repeats` times, returns elapsed seconds."""
    times = []
    for _ in range(num_repeats):
        model = model_factory()
        start = time.perf_counter()
        model.fit(X, y)
        times.append(time.perf_counter() - start)
    return times


def run_experiments(
    datasets: List[Tuple[str, List[float], List[float]]]
) -> Dict[str, Dict[str, List[float]]]:
    """Runs every implemented model on every dataset, returns raw timing results."""
    results = {}
    for name, X, y in datasets:
        print(f"Dataset {name} ({len(X)} probek)")
        dataset_results = {
            "sequential": measure_time(lr.LinearRegressionSequential, X, y),
            "numpy": measure_time(lr.LinearRegressionNumpy, X, y),
        }
        for num_workers in WORKER_COUNTS:
            dataset_results[f"threads_{num_workers}"] = measure_time(
                lambda nw=num_workers: lr.LinearRegressionThreads(nw), X, y
            )
            dataset_results[f"processes_{num_workers}"] = measure_time(
                lambda nw=num_workers: lr.LinearRegressionProcess(nw), X, y
            )
        results[name] = dataset_results
    return results


def _dataset_order(name: str) -> int:
    return int(name) if name.isdigit() else 0


def plot_comparison(results: Dict[str, Dict[str, List[float]]], out_path: str) -> None:
    """Bar chart comparing average fit() time of each method, per dataset size."""
    dataset_names = sorted(results.keys(), key=_dataset_order)
    methods = ["sequential", "numpy", "threads_4", "processes_4"]
    width = 0.2

    plt.figure(figsize=(8, 5))
    for i, method in enumerate(methods):
        avg_times = [
            sum(results[name][method]) / len(results[name][method])
            for name in dataset_names
        ]
        offsets = [xi + i * width for xi in range(len(dataset_names))]
        plt.bar(offsets, avg_times, width=width, label=method)

    plt.xticks(
        [xi + width * (len(methods) - 1) / 2 for xi in range(len(dataset_names))],
        dataset_names,
    )
    plt.xlabel("Liczba probek w zbiorze danych")
    plt.ylabel("Sredni czas fit() [s]")
    plt.yscale("log")
    plt.title("Porownanie czasu dzialania metod regresji liniowej")
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_path)
    plt.close()


def plot_scaling(results: Dict[str, Dict[str, List[float]]], out_path: str) -> None:
    """Line chart: fit() time vs. number of threads/processes, for the biggest dataset."""
    largest = max(results.keys(), key=_dataset_order)
    dataset_results = results[largest]

    plt.figure(figsize=(8, 5))
    for kind in ("threads", "processes"):
        avg_times = [
            sum(dataset_results[f"{kind}_{nw}"]) / len(dataset_results[f"{kind}_{nw}"])
            for nw in WORKER_COUNTS
        ]
        plt.plot(WORKER_COUNTS, avg_times, marker="o", label=kind)

    plt.xlabel("Liczba watkow / procesow")
    plt.ylabel("Sredni czas fit() [s]")
    plt.title(f"Skalowanie czasu dzialania (zbior {largest} probek)")
    plt.legend()
    plt.tight_layout()
    plt.savefig(out_path)
    plt.close()


def main() -> None:
    """Runs script."""
    args = get_args()

    datasets = load_datasets(args.datasets_dir)
    if not datasets:
        raise SystemExit(f"Nie znaleziono zadnego zbioru danych (*.pkl) w {args.datasets_dir}")

    results = run_experiments(datasets)

    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "time_measurements.json"), "w") as f:
        json.dump(results, f, indent=2)

    plot_comparison(results, os.path.join(args.out_dir, "comparison.png"))
    plot_scaling(results, os.path.join(args.out_dir, "scaling.png"))

    print(f"Wyniki zapisano w {args.out_dir}")


if __name__ == "__main__":
    main()
