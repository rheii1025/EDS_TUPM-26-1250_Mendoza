"""Statistical functions (NumPy) and plain-language interpretation helpers.

Conventions (also stated in the application and the paper):
* Variance and standard deviation are SAMPLE statistics (ddof = 1).
* Skewness is the Fisher-Pearson moment coefficient g1 = m3 / m2^(3/2),
  with m_k = mean((x - mean)^k).
* Correlation is reported as Pearson r (linear) and Spearman rho (rank based).
"""
import numpy as np
import pandas as pd

from . import config as C
from .errors import InsufficientDataError


def _valid(x):
    arr = np.asarray(x, dtype=float)
    return arr[~np.isnan(arr)]


def skewness(x):
    """Fisher-Pearson moment coefficient of skewness, or None if undefined."""
    x = _valid(x)
    if x.size < 3:
        return None
    centred = x - x.mean()
    m2 = np.mean(centred ** 2)
    if m2 == 0:
        return None
    return float(np.mean(centred ** 3) / m2 ** 1.5)


def descriptive(x, label="variable"):
    """Count, mean, median, sample std, sample variance, range, IQR and skewness."""
    x = _valid(x)
    if x.size < 2:
        raise InsufficientDataError(
            f"At least 2 valid observations are needed to describe {label}; found {x.size}."
        )
    q1, q3 = np.percentile(x, [25, 75])
    return {
        "n": int(x.size),
        "mean": float(np.mean(x)),
        "median": float(np.median(x)),
        "std": float(np.std(x, ddof=C.DDOF)),
        "variance": float(np.var(x, ddof=C.DDOF)),
        "min": float(np.min(x)),
        "max": float(np.max(x)),
        "range": float(np.max(x) - np.min(x)),
        "q1": float(q1),
        "q3": float(q3),
        "iqr": float(q3 - q1),
        "skewness": skewness(x),
    }


def iqr_bounds(x):
    """Lower and upper fences of the IQR rule."""
    x = _valid(x)
    q1, q3 = np.percentile(x, [25, 75])
    iqr = q3 - q1
    return float(q1 - C.IQR_FACTOR * iqr), float(q3 + C.IQR_FACTOR * iqr)


def flag_outliers(series):
    """Boolean mask (aligned to the series) marking values outside the IQR fences.

    Outliers are only FLAGGED. Removal is a separate, documented decision.
    """
    values = series.to_numpy(dtype=float)
    low, high = iqr_bounds(values)
    flags = np.zeros(values.shape, dtype=bool)
    ok = ~np.isnan(values)
    flags[ok] = (values[ok] < low) | (values[ok] > high)
    return flags, low, high


def outlier_summary(series, label):
    flags, low, high = flag_outliers(series)
    n = int(np.count_nonzero(~np.isnan(series.to_numpy(dtype=float))))
    return {
        "variable": label,
        "method": f"IQR rule, {C.IQR_FACTOR} x IQR beyond Q1 and Q3",
        "lower_fence": low,
        "upper_fence": high,
        "flagged": int(flags.sum()),
        "percent": float(100.0 * flags.sum() / n) if n else 0.0,
        "n": n,
    }


def correlation(x, y):
    """Pearson r and Spearman rho for two numeric arrays, with explicit failure notes."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    mask = ~(np.isnan(x) | np.isnan(y))
    x, y = x[mask], y[mask]
    n = int(x.size)
    result = {"n": n, "pearson": None, "spearman": None, "slope": None, "intercept": None, "note": ""}
    if n < 3:
        result["note"] = "Fewer than 3 paired observations; correlation not computed."
        return result
    if np.std(x) == 0 or np.std(y) == 0:
        result["note"] = "One variable is constant; correlation is undefined."
        return result
    result["pearson"] = float(np.corrcoef(x, y)[0, 1])
    rank_x = pd.Series(x).rank().to_numpy()
    rank_y = pd.Series(y).rank().to_numpy()
    result["spearman"] = float(np.corrcoef(rank_x, rank_y)[0, 1])
    slope, intercept = np.polyfit(x, y, 1)
    result["slope"], result["intercept"] = float(slope), float(intercept)
    return result


def strength_label(r):
    if r is None:
        return "undefined"
    a = abs(r)
    if a < 0.1:
        return "negligible"
    if a < 0.3:
        return "weak"
    if a < 0.5:
        return "moderate"
    if a < 0.7:
        return "fairly strong"
    return "strong"


def window_table(df, freq, start_hours, min_obs):
    """Aggregate one-second data into fixed windows (e.g. '1min', '10min').

    Returns one row per (group, day, window) with the mean deviation, the sample
    standard deviation (volatility) and the number of valid seconds. Windows with
    fewer than `min_obs` valid seconds are dropped and counted by the caller.
    """
    work = pd.DataFrame(
        {
            "group": df["group"].to_numpy(),
            "day": df["timestamp"].dt.normalize().to_numpy(),
            "window": df["timestamp"].dt.floor(freq).to_numpy(),
            "deviation_mhz": df["deviation_mhz"].to_numpy(),
        }
    )
    table = (
        work.groupby(["group", "day", "window"], sort=True)["deviation_mhz"]
        .agg(mean_dev="mean", std_dev="std", n="count")
        .reset_index()
    )
    total = len(table)
    table = table[table["n"] >= min_obs].dropna(subset=["std_dev"]).copy()
    offset_min = table["group"].map({g: h * 60 for g, h in start_hours.items()})
    minutes_from_midnight = (table["window"] - table["day"]).dt.total_seconds() / 60.0
    table["minute_in_window"] = minutes_from_midnight - offset_min
    table.attrs["dropped"] = int(total - len(table))
    return table


def interpret(stats):
    """Build plain-language interpretations from the computed numbers.

    Every number in the text comes from `stats`; nothing is typed in by hand.
    """
    g = stats["groups"]
    names = list(g.keys())
    lines = {}

    ov = stats["overall"]["deviation_mhz"]
    gap = ov["mean"] - ov["median"]
    sym = (
        "The mean and median are close, so a typical second is well represented by the mean."
        if abs(gap) < 0.1 * ov["std"]
        else "The mean and median differ noticeably, so extreme seconds are pulling the mean."
    )
    lines["descriptive"] = (
        f"Across {ov['n']:,} cleaned seconds the frequency deviation from {C.NOMINAL_HZ:.0f} Hz has a "
        f"mean of {ov['mean']:+.2f} mHz and a median of {ov['median']:+.2f} mHz, with a sample standard "
        f"deviation of {ov['std']:.2f} mHz (variance {ov['variance']:.1f} mHz squared). {sym}"
    )

    sk = ov["skewness"]
    if sk is None:
        skew_text = "Skewness could not be computed."
    else:
        direction = "right (more high-frequency excursions)" if sk > 0.1 else (
            "left (more low-frequency excursions)" if sk < -0.1 else "close to symmetric")
        skew_text = f"Skewness is {sk:+.2f}, so the distribution is {direction}."
    lines["distribution"] = (
        f"The deviation spans {ov['range']:.1f} mHz (IQR {ov['iqr']:.2f} mHz). {skew_text} "
        "Most seconds are concentrated near the centre while a few extreme seconds widen the range."
    )

    out = stats["outliers"]["deviation_mhz"]
    out_r = stats["outliers"]["rocof_mhz_s"]
    lines["outliers"] = (
        f"The IQR rule flagged {out['flagged']:,} deviation values ({out['percent']:.2f}%) and "
        f"{out_r['flagged']:,} rate-of-change values ({out_r['percent']:.2f}%). These are statistical "
        "flags only: they may reflect real operating events (for example a generation or demand "
        "change), measurement issues, or valid variation, and none were removed."
    )

    corr = stats["correlation"]["overall"]
    if corr["pearson"] is None:
        lines["correlation"] = f"Correlation could not be computed: {corr['note']}"
    else:
        sign = "positive" if corr["pearson"] > 0 else "negative"
        lines["correlation"] = (
            f"Across {corr['n']:,} ten-minute windows, mean deviation and volatility have a "
            f"{strength_label(corr['pearson'])} {sign} linear association (Pearson r = {corr['pearson']:+.3f}; "
            f"Spearman rho = {corr['spearman']:+.3f}). This is an association, not proof of cause, and "
            "neighbouring windows are not independent."
        )

    if len(names) >= 2:
        a, b = names[0], names[1]
        va, vb = g[a]["volatility_1min"]["mean"], g[b]["volatility_1min"]["mean"]
        higher, lower = (a, b) if va >= vb else (b, a)
        ratio = max(va, vb) / min(va, vb) if min(va, vb) > 0 else float("nan")
        lines["groups"] = (
            f"Mean 1-minute volatility is {va:.2f} mHz for {C.GROUP_LABELS[a]} and {vb:.2f} mHz for "
            f"{C.GROUP_LABELS[b]}. {C.GROUP_LABELS[higher]} is about {ratio:.2f} times as volatile as "
            f"{C.GROUP_LABELS[lower]} within this {stats['n_days']}-day sample. Differences describe this "
            "sample only and do not identify the cause."
        )
    return lines
