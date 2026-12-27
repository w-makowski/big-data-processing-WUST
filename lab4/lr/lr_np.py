from typing import List

import numpy as np

from lr import base


class LinearRegressionNumpy(base.LinearRegression):
    def fit(self, X: List[float], y: List[float]) -> base.LinearRegression:
        x_arr = np.asarray(X, dtype=float)
        y_arr = np.asarray(y, dtype=float)

        n = x_arr.size
        sum_x = x_arr.sum()
        sum_y = y_arr.sum()
        sum_xy = np.dot(x_arr, y_arr)
        sum_xx = np.dot(x_arr, x_arr)

        self._coef = base.coef_from_sums(n, sum_x, sum_y, sum_xy, sum_xx)
        return self
