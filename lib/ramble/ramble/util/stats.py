# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import decimal
import enum
import functools
import math
import statistics
from typing import Dict, List, Optional, Sequence, Tuple, Union

from ramble.util.module_utils import import_module

NA = "NA"


def _decimal_places(value: float) -> int:
    """Returns the number of decimal places of a value"""
    d = decimal.Decimal(str(value))
    exponent = d.as_tuple().exponent
    if not isinstance(exponent, int):
        raise ValueError(f"Invalid decimal value {value}")
    return max(0, -exponent)


def _max_decimal_places(values: List[float]) -> int:
    """Returns the max decimal places of a list of values"""
    return max(_decimal_places(v) for v in values)


class ConfidenceLevel(enum.Enum):
    CL_99 = 0.99
    CL_95 = 0.95
    CL_90 = 0.90
    CL_50 = 0.50


class _StatsCache:
    """Lazy per-sequence cache shared when computing multiple statistics."""

    __slots__ = ("_values", "_mean", "_stdev", "_max_dec", "_margins")

    def __init__(self, values: List[float]):
        self._values = values
        self._mean: Optional[float] = None
        self._stdev: Optional[float] = None
        self._max_dec: Optional[int] = None
        self._margins: Dict[ConfidenceLevel, float] = {}

    def mean(self) -> float:
        if self._mean is None:
            self._mean = statistics.mean(self._values)
        return self._mean

    def stdev(self) -> float:
        if self._stdev is None:
            self._stdev = statistics.stdev(self._values, xbar=self.mean())
        return self._stdev

    def max_decimal_places(self) -> int:
        if self._max_dec is None:
            self._max_dec = _max_decimal_places(self._values)
        return self._max_dec

    def margin_of_error(self, cl: ConfidenceLevel) -> float:
        if cl not in self._margins:
            self._margins[cl] = _calculate_margin_of_error(self._values, cl, stdev=self.stdev())
        return self._margins[cl]


class StatsBase:
    min_count: int = 1
    name: str = ""

    def compute(self, values: List[float]) -> Union[float, str]:
        return self._compute(values, _StatsCache(values))

    def _compute(self, values: List[float], cache: _StatsCache) -> Union[float, str]:
        if type(self).compute is not StatsBase.compute:
            return self.compute(values)
        raise NotImplementedError

    def get_unit(self, unit: str) -> str:
        return unit

    def _report(
        self, values: List[float], unit: str, cache: _StatsCache
    ) -> Tuple[Union[float, str], str, str]:
        label = f"summary::{self.name}"
        if len(values) < self.min_count:
            return (NA, "", label)
        return (self._compute(values, cache), self.get_unit(unit), label)

    def report(self, values: List[float], unit: str) -> Tuple[Union[float, str], str, str]:
        return self._report(values, unit, _StatsCache(values))

    @classmethod
    def report_many(
        cls, stats: Sequence["StatsBase"], values: List[float], unit: str
    ) -> List[Tuple[Union[float, str], str, str]]:
        """Compute report tuples for stats while sharing intermediate values."""
        cache = _StatsCache(values)
        return [statistic._report(values, unit, cache) for statistic in stats]


class StatsMin(StatsBase):
    name = "min"

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return min(values)


class StatsMax(StatsBase):
    name = "max"

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return max(values)


class StatsMean(StatsBase):
    name = "mean"

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return round(cache.mean(), cache.max_decimal_places())


class StatsHarmonicMean(StatsBase):
    name = "harmonic_mean"

    def _compute(self, values: List[float], cache: _StatsCache) -> Union[float, str]:
        try:
            return round(statistics.harmonic_mean(values), cache.max_decimal_places())
        except statistics.StatisticsError:
            return NA


class StatsMedian(StatsBase):
    name = "median"

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return round(statistics.median(values), cache.max_decimal_places())


class StatsVar(StatsBase):
    name = "variance"
    min_count = 2

    def get_unit(self, unit: str) -> str:
        return f"{unit}^2"

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return round(
            statistics.variance(values, xbar=cache.mean()), 2 * cache.max_decimal_places()
        )


class StatsStdev(StatsBase):
    name = "stdev"
    min_count = 2

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        return round(cache.stdev(), cache.max_decimal_places())


class StatsCoefficientOfVariation(StatsBase):
    name = "cv"
    min_count = 2

    def _compute(self, values: List[float], cache: _StatsCache) -> Union[float, str]:
        mean = cache.mean()
        # Only guard against zero mean.
        # While CV isn\'t particularly meaningful when negative values are present,
        # calculate anyway and leave the interpretation to individual experiments.
        if not mean:
            return NA
        return round(cache.stdev() / mean, 4)

    def get_unit(self, unit: str) -> str:
        # `unit` unused
        del unit
        return ""


@functools.lru_cache(maxsize=128)
def _critical_value(cl_value: float, degrees_freedom: Optional[int]) -> float:
    """Return the cached t-score (when degrees_freedom is set) or z-score critical value."""
    scipy_stats = import_module("scipy.stats")
    alpha = 1 - (1 - cl_value) / 2
    if degrees_freedom is not None:
        return float(scipy_stats.t.ppf(alpha, degrees_freedom))
    return float(scipy_stats.norm.ppf(alpha))


def _calculate_margin_of_error(
    values: List[float], cl: ConfidenceLevel, stdev: Optional[float] = None
) -> float:
    """Calculates the margin of error for a given confidence interval."""
    n = len(values)
    if stdev is None:
        stdev = statistics.stdev(values)

    # For small sample sizes (n < 30), a t-distribution is more accurate.
    # For larger samples, the z-score is a good approximation.
    degrees_freedom = n - 1 if n < 30 else None
    score = _critical_value(cl.value, degrees_freedom)
    return score * (stdev / math.sqrt(n))


class StatsConfidenceIntervalBase(StatsBase):
    min_count = 2
    confidence_level: ConfidenceLevel
    is_upper: bool

    def _compute(self, values: List[float], cache: _StatsCache) -> float:
        mean = cache.mean()
        margin_of_error = cache.margin_of_error(self.confidence_level)
        res = mean + margin_of_error if self.is_upper else mean - margin_of_error
        return round(res, cache.max_decimal_places())


class StatsConfidenceIntervalLower99(StatsConfidenceIntervalBase):
    name = "ci_99_lower"
    confidence_level = ConfidenceLevel.CL_99
    is_upper = False


class StatsConfidenceIntervalUpper99(StatsConfidenceIntervalBase):
    name = "ci_99_upper"
    confidence_level = ConfidenceLevel.CL_99
    is_upper = True


class StatsConfidenceIntervalLower95(StatsConfidenceIntervalBase):
    name = "ci_95_lower"
    confidence_level = ConfidenceLevel.CL_95
    is_upper = False


class StatsConfidenceIntervalUpper95(StatsConfidenceIntervalBase):
    name = "ci_95_upper"
    confidence_level = ConfidenceLevel.CL_95
    is_upper = True


class StatsConfidenceIntervalLower90(StatsConfidenceIntervalBase):
    name = "ci_90_lower"
    confidence_level = ConfidenceLevel.CL_90
    is_upper = False


class StatsConfidenceIntervalUpper90(StatsConfidenceIntervalBase):
    name = "ci_90_upper"
    confidence_level = ConfidenceLevel.CL_90
    is_upper = True


class StatsConfidenceIntervalLower50(StatsConfidenceIntervalBase):
    name = "ci_50_lower"
    confidence_level = ConfidenceLevel.CL_50
    is_upper = False


class StatsConfidenceIntervalUpper50(StatsConfidenceIntervalBase):
    name = "ci_50_upper"
    confidence_level = ConfidenceLevel.CL_50
    is_upper = True


all_stats = [
    StatsMin(),
    StatsMax(),
    StatsMean(),
    StatsHarmonicMean(),
    StatsMedian(),
    StatsVar(),
    StatsStdev(),
    StatsCoefficientOfVariation(),
    StatsConfidenceIntervalUpper99(),
    StatsConfidenceIntervalUpper95(),
    StatsConfidenceIntervalUpper90(),
    StatsConfidenceIntervalUpper50(),
    StatsConfidenceIntervalLower50(),
    StatsConfidenceIntervalLower90(),
    StatsConfidenceIntervalLower95(),
    StatsConfidenceIntervalLower99(),
]


def report_all(values: List[float], unit: str) -> List[Tuple[Union[float, str], str, str]]:
    """Compute report tuples for all_stats while sharing intermediate values."""
    return StatsBase.report_many(all_stats, values, unit)
