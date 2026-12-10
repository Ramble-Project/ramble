# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

import contextlib
import math
import statistics
from unittest import mock

import pytest

from ramble.util import stats


@pytest.mark.parametrize(
    "statistic,input_values,input_units,output",
    [
        (stats.StatsMin(), [-2, 0, 2, 5.5], "s", (-2, "s", "summary::min")),
        (stats.StatsMax(), [-2, 0, 2, 5.5], "s", (5.5, "s", "summary::max")),
        # Test for scientific notation support
        (stats.StatsMean(), [-2, 0, 2, 5.5, 1.45e1], "s", (4, "s", "summary::mean")),
        (
            stats.StatsHarmonicMean(),
            [2, 3, 5],
            "s",
            (3.0, "s", "summary::harmonic_mean"),
        ),
        (
            stats.StatsHarmonicMean(),
            [2, 3, 5, -1],
            "s",
            ("NA", "s", "summary::harmonic_mean"),
        ),
        # Test for large scientific-notation floats (>= 1e16)
        (stats.StatsMean(), [1e16, 2e16], "flops", (1.5e16, "flops", "summary::mean")),
        (stats.StatsMedian(), [-2, 0, 2, 5.5], "s", (1.0, "s", "summary::median")),
        (stats.StatsVar(), [-2, 0, 2, 5.5], "s", (10.23, "s^2", "summary::variance")),
        (stats.StatsVar(), [0.1, 0.2], "s", (0.01, "s^2", "summary::variance")),
        (stats.StatsVar(), [3], "s", ("NA", "", "summary::variance")),
        (stats.StatsStdev(), [-2, 0, 2, 5.5], "s", (3.2, "s", "summary::stdev")),
        (stats.StatsStdev(), [3], "s", ("NA", "", "summary::stdev")),
        (stats.StatsCoefficientOfVariation(), [3], "s", ("NA", "", "summary::cv")),
        (stats.StatsCoefficientOfVariation(), [3, -3], "s", ("NA", "", "summary::cv")),
        (
            stats.StatsCoefficientOfVariation(),
            [6.79, 5.6, 4.31, 5.5],
            "s",
            (0.1826, "", "summary::cv"),
        ),
        (
            stats.StatsCoefficientOfVariation(),
            [100.1, 104.2, 97.5],
            "s",
            (0.0336, "", "summary::cv"),
        ),
        (
            stats.StatsCoefficientOfVariation(),
            [100, 105, 95],
            "s",
            (0.05, "", "summary::cv"),
        ),
        (
            stats.StatsConfidenceIntervalLower95(),
            [1, 2, 3, 4, 5],
            "s",
            (1.0, "s", "summary::ci_95_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper95(),
            [1, 2, 3, 4, 5],
            "s",
            (5.0, "s", "summary::ci_95_upper"),
        ),
        (
            stats.StatsConfidenceIntervalLower95(),
            [1],
            "s",
            ("NA", "", "summary::ci_95_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper95(),
            [1],
            "s",
            ("NA", "", "summary::ci_95_upper"),
        ),
        # Test case with a larger sample size to verify z-score approximation
        (
            stats.StatsConfidenceIntervalLower95(),
            list(range(1, 31)),
            "s",
            (12.0, "s", "summary::ci_95_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper95(),
            list(range(1, 31)),
            "s",
            (19.0, "s", "summary::ci_95_upper"),
        ),
        (
            stats.StatsConfidenceIntervalLower99(),
            list(range(1, 31)),
            "s",
            (11.0, "s", "summary::ci_99_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper99(),
            list(range(1, 31)),
            "s",
            (20.0, "s", "summary::ci_99_upper"),
        ),
        (
            stats.StatsConfidenceIntervalLower90(),
            list(range(1, 31)),
            "s",
            (13.0, "s", "summary::ci_90_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper90(),
            list(range(1, 31)),
            "s",
            (18.0, "s", "summary::ci_90_upper"),
        ),
        (
            stats.StatsConfidenceIntervalLower50(),
            list(range(1, 31)),
            "s",
            (14.0, "s", "summary::ci_50_lower"),
        ),
        (
            stats.StatsConfidenceIntervalUpper50(),
            list(range(1, 31)),
            "s",
            (17.0, "s", "summary::ci_50_upper"),
        ),
    ],
)
def test_stats_for_repeat_foms(statistic, input_values, input_units, output):
    assert statistic.report(input_values, input_units) == output
    results = {res[2]: res for res in stats.report_all(input_values, input_units)}
    assert results[f"summary::{statistic.name}"] == output
    if len(input_values) >= statistic.min_count:
        assert statistic.compute(input_values) == output[0]


def test_report_all_empty_values():
    results = stats.report_all([], "s")
    assert results == [(stats.NA, "", f"summary::{stat.name}") for stat in stats.all_stats]


def test_report_many_and_custom_subclass():
    class CustomSum(stats.StatsBase):
        name = "sum"

        def compute(self, values):
            return sum(values)

    with pytest.raises(NotImplementedError):
        stats.StatsBase().compute([1.0, 2.0])

    results = stats.StatsBase.report_many([stats.StatsMean(), CustomSum()], [1.0, 2.0, 3.0], "s")
    assert results == [
        (2.0, "s", "summary::mean"),
        (6.0, "s", "summary::sum"),
    ]


def test_report_all_caches_intermediates():
    values = [1.2, 2.4, 3.6, 4.8, 6.0]
    expected_mean = statistics.mean(values)
    with contextlib.ExitStack() as stack:
        mock_mean = stack.enter_context(
            mock.patch.object(statistics, "mean", wraps=statistics.mean)
        )
        mock_variance = stack.enter_context(
            mock.patch.object(statistics, "variance", wraps=statistics.variance)
        )
        mock_stdev = stack.enter_context(
            mock.patch.object(statistics, "stdev", wraps=statistics.stdev)
        )
        mock_max_dec = stack.enter_context(
            mock.patch.object(stats, "_max_decimal_places", wraps=stats._max_decimal_places)
        )
        mock_moe = stack.enter_context(
            mock.patch.object(
                stats, "_calculate_margin_of_error", wraps=stats._calculate_margin_of_error
            )
        )
        stats.report_all(values, "s")

    assert mock_mean.call_count == 1
    assert mock.call(values, xbar=expected_mean) in mock_variance.call_args_list
    mock_stdev.assert_called_once_with(values, xbar=expected_mean)
    assert mock_max_dec.call_count == 1
    assert mock_moe.call_count == len(stats.ConfidenceLevel)


def test_critical_value_lru_cache():
    stats._critical_value.cache_clear()

    # Small sample (t-distribution, n < 30)
    stats.report_all([1.0, 2.0, 3.0, 4.0, 5.0], "s")
    info_after_first = stats._critical_value.cache_info()
    assert info_after_first.misses == len(stats.ConfidenceLevel)
    assert info_after_first.hits == 0

    # Same sample size reuses cached t-scores
    stats.report_all([10.0, 20.0, 30.0, 40.0, 50.0], "s")
    info_after_second = stats._critical_value.cache_info()
    assert info_after_second.misses == len(stats.ConfidenceLevel)
    assert info_after_second.hits == len(stats.ConfidenceLevel)

    # Large sample (z-score, n >= 30) populates once and reuses for other n >= 30
    stats.report_all(list(range(1, 31)), "s")
    info_after_large_1 = stats._critical_value.cache_info()
    assert info_after_large_1.misses == 2 * len(stats.ConfidenceLevel)

    stats.report_all(list(range(1, 41)), "s")
    info_after_large_2 = stats._critical_value.cache_info()
    assert info_after_large_2.misses == 2 * len(stats.ConfidenceLevel)
    assert info_after_large_2.hits == 2 * len(stats.ConfidenceLevel)


def test_calculate_margin_of_error():
    data = [
        3.71,
        4.28,
        6.93,
        5.07,
        5.60,
        5.45,
        4.57,
        5.05,
        4.78,
        5.48,
        4.89,
        5.65,
        8.25,
        6.28,
        6.38,
        6.82,
        2.79,
        4.65,
        4.18,
        4.69,
        5.90,
        5.64,
        4.05,
        5.33,
        3.85,
        4.37,
        5.03,
        6.72,
        4.33,
        4.77,
    ]

    assert math.isclose(
        stats._calculate_margin_of_error(data, stats.ConfidenceLevel.CL_99), 0.531, abs_tol=1e-3
    )
    assert math.isclose(
        stats._calculate_margin_of_error(data, stats.ConfidenceLevel.CL_95), 0.404, abs_tol=1e-3
    )
    assert math.isclose(
        stats._calculate_margin_of_error(data, stats.ConfidenceLevel.CL_90), 0.339, abs_tol=1e-3
    )
    assert math.isclose(
        stats._calculate_margin_of_error(data, stats.ConfidenceLevel.CL_50), 0.139, abs_tol=1e-3
    )
