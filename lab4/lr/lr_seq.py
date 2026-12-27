from typing import List

from lr import base


class LinearRegressionSequential(base.LinearRegression):
    def fit(self, X: List[float], y: List[float]) -> base.LinearRegression:
        n, sum_x, sum_y, sum_xy, sum_xx = base.partial_sums(X, y)
        self._coef = base.coef_from_sums(n, sum_x, sum_y, sum_xy, sum_xx)
        return self
