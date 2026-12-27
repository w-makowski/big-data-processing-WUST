from __future__ import annotations

import abc
from typing import List
from typing import Sequence
from typing import Tuple

import numpy as np


class ScikitPredictor(abc.ABC):
    @abc.abstractmethod
    def fit(self, X, y):
        pass

    @abc.abstractmethod
    def predict(self, X):
        pass


class LinearRegression(ScikitPredictor):
    def __init__(self):
        self._coef = None

    @abc.abstractmethod
    def fit(self, X: List[float], y: List[float]) -> LinearRegression:
        pass

    def predict(self, X: List[float]) -> np.ndarray:
        if self._coef is None:
            raise RuntimeError("Please fit model before prediction")

        return self._coef[0] + self._coef[1] * np.array(X)


def partial_sums(
    X: Sequence[float], y: Sequence[float]
) -> Tuple[int, float, float, float, float]:
    """Sums needed for the closed-form OLS formula, computed for one chunk of data.

    Summing is linear, so sums of disjoint chunks can simply be added up to get
    the sums for the whole dataset - this is what makes the batched thread/process
    implementations correct.
    """
    n = len(X)
    sum_x = sum(X)
    sum_y = sum(y)
    sum_xy = sum(xi * yi for xi, yi in zip(X, y))
    sum_xx = sum(xi * xi for xi in X)
    return n, sum_x, sum_y, sum_xy, sum_xx


def coef_from_sums(
    n: float, sum_x: float, sum_y: float, sum_xy: float, sum_xx: float
) -> Tuple[float, float]:
    """Closed-form simple linear regression coefficients (intercept, slope)."""
    b1 = (n * sum_xy - sum_x * sum_y) / (n * sum_xx - sum_x**2)
    b0 = (sum_y - b1 * sum_x) / n
    return b0, b1
