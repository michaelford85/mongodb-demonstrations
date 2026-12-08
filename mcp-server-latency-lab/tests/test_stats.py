import math

from bench.stats import percentile, summarize

import pytest


def test_percentile_basics():
    assert percentile([5], 50) == 5
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 50) == 5.5
    assert percentile([1, 2, 3, 4], 0) == 1
    assert percentile([1, 2, 3, 4], 100) == 4


def test_summarize_keys_and_values():
    s = summarize([1, 2, 3, 4, 5])
    assert s["n"] == 5
    assert s["min_ms"] == 1 and s["max_ms"] == 5
    assert s["mean_ms"] == 3
    assert s["p50_ms"] == 3
    assert math.isclose(s["stddev_ms"], math.sqrt(2), rel_tol=1e-3)


def test_summarize_empty_raises():
    with pytest.raises(ValueError):
        summarize([])


def test_summarize_is_stable():
    values = [10.0 * i for i in range(1, 101)]
    a, b = summarize(values), summarize(values)
    assert a == b
