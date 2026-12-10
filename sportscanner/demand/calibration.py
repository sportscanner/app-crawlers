"""Pure helpers: score a probability model and calibrate it (no database)."""

from typing import Dict, List, Sequence, Tuple

N_BINS = 10
MIN_BIN_SAMPLES = 50
P_FLOOR, P_CEIL = 0.001, 0.999

# (probability, number of slots, number that sold out) for one distinct score.
Group = Tuple[float, float, float]
# Calibration curve: (x, y) points, x ascending, y non-decreasing.
Points = List[Tuple[float, float]]


def brier(groups: Sequence[Group], mapping=None) -> float:
    """Brier score over grouped scores, optionally after mapping each score.

    For a group of n slots sharing score f with s sell-outs the squared error
    sums to n*f^2 - 2*f*s + s, so the groups never need expanding.
    """
    total = 0.0
    err = 0.0
    for p, n, s in groups:
        f = mapping(p) if mapping else p
        err += n * f * f - 2 * f * s + s
        total += n
    return err / total if total else float("nan")


def base_rate_brier(groups: Sequence[Group], base: float) -> float:
    return brier([(base, n, s) for _p, n, s in groups])


def bin_stats(groups: Sequence[Group], n_bins: int = N_BINS) -> List[Dict]:
    """Equal-width bins over [0, 1]: slot count, sell-outs and mean score."""
    bins = [
        {"lo": i / n_bins, "hi": (i + 1) / n_bins, "n": 0.0, "sold": 0.0, "sum_p": 0.0}
        for i in range(n_bins)
    ]
    for p, n, s in groups:
        b = bins[min(int(p * n_bins), n_bins - 1)]
        b["n"] += n
        b["sold"] += s
        b["sum_p"] += p * n
    for b in bins:
        b["mean_pred"] = b["sum_p"] / b["n"] if b["n"] else None
        b["actual"] = b["sold"] / b["n"] if b["n"] else None
    return bins


def _pool_adjacent_violators(ys: List[float], ws: List[float]) -> List[float]:
    blocks: List[List[float]] = []  # [weighted mean, weight, count]
    for y, w in zip(ys, ws):
        blocks.append([y, w, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, c2 = blocks.pop()
            m1, w1, c1 = blocks.pop()
            w = w1 + w2
            blocks.append([(m1 * w1 + m2 * w2) / w, w, c1 + c2])
    out: List[float] = []
    for mean, _w, count in blocks:
        out.extend([mean] * int(count))
    return out


def fit_calibration(bins: Sequence[Dict], min_samples: int = MIN_BIN_SAMPLES) -> Points:
    """Monotone map from raw score to observed sell-out rate.

    One point per non-empty bin, at its mean score. A bin with at least `min_samples` slots
    maps to its observed rate. A thinner bin is shrunk toward its mean score
    corrected by the error of the nearest well-sampled bin below it, so a handful of top-scoring slots cannot drag the curve back to the
    raw, uncalibrated score. Pool-adjacent-violators then makes the curve
    non-decreasing, weighting each bin by its slot count. Empty bins add no
    point; interpolation bridges them.
    """
    xs, ys, ws = [], [], []
    offset = 0.0  # observed minus predicted rate in the last bin with enough samples
    for b in bins:
        if not b["n"]:
            continue
        if b["n"] >= min_samples:
            y = b["actual"]
            offset = b["actual"] - b["mean_pred"]
        else:
            prior = min(max(b["mean_pred"] + offset, P_FLOOR), P_CEIL)
            y = (b["sold"] + min_samples * prior) / (b["n"] + min_samples)
        xs.append(b["mean_pred"])
        ys.append(y)
        ws.append(b["n"])
    ys = _pool_adjacent_violators(ys, ws)
    return list(zip(xs, ys))


def apply_calibration(points: Points, p: float) -> float:
    """Linear interpolation between points, flat beyond the first and last."""
    if not points:
        return min(max(p, P_FLOOR), P_CEIL)
    if p <= points[0][0]:
        y = points[0][1]
    elif p >= points[-1][0]:
        y = points[-1][1]
    else:
        y = points[-1][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x0 <= p <= x1:
                y = y0 + (y1 - y0) * (p - x0) / (x1 - x0) if x1 > x0 else y1
                break
    return min(max(y, P_FLOOR), P_CEIL)
