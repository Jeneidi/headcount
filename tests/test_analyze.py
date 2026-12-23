import numpy as np

from bench.analyze import interval, paired


def test_interval_covers_the_truth_about_95_percent_of_the_time():
    rng = np.random.default_rng(1)
    hits = 0
    for i in range(200):
        _, lo, hi = interval(rng.binomial(3, 0.6, 28) / 3, seed=i)
        hits += lo <= 0.6 <= hi
    assert 0.88 <= hits / 200 <= 0.99


def test_pairing_only_uses_runs_both_arms_have():
    a = {("x", 0): {"m": 1}, ("x", 1): {"m": 1}, ("y", 0): {"m": 0}}
    b = {("x", 0): {"m": 0}, ("y", 0): {"m": 0}, ("z", 0): {"m": 1}}
    assert paired(a, b, "m")[0] == 0.5  # x gained 1, y gained 0, the unmatched runs are ignored
