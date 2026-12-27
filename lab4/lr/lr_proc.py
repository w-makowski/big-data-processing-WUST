import math
from concurrent.futures import ProcessPoolExecutor
from typing import List
from typing import Tuple

from lr import base


def _partial_sums_chunk(chunk: Tuple[List[float], List[float]]):
    """Module-level helper so it can be pickled and sent to worker processes."""
    x_chunk, y_chunk = chunk
    return base.partial_sums(x_chunk, y_chunk)


class LinearRegressionProcess(base.LinearRegression):
    def __init__(self, num_workers: int = 4):
        super().__init__()
        self.num_workers = num_workers

    def fit(self, X: List[float], y: List[float]) -> base.LinearRegression:
        n = len(X)
        num_workers = max(1, min(self.num_workers, n))
        chunk_size = math.ceil(n / num_workers)
        chunks = [
            (X[i : i + chunk_size], y[i : i + chunk_size])
            for i in range(0, n, chunk_size)
        ]

        with ProcessPoolExecutor(max_workers=num_workers) as executor:
            partials = list(executor.map(_partial_sums_chunk, chunks))

        totals = [sum(values) for values in zip(*partials)]
        self._coef = base.coef_from_sums(*totals)
        return self
