"""Eight-stage research pipeline: Load, Standardize, Filter, Clean, Analyze,
Visualize, (Present happens in Flask), Export.

Nothing here knows about Flask, users or sessions. Every reported number is
computed from the dataset in data/raw; nothing is hard-coded.
"""
import hashlib
import json
import platform
import sys
import time
import warnings
from datetime import datetime, timezone

import matplotlib
import numpy as np
import pandas as pd

from . import config as C
from . import stats as S
from . import visuals as V
from .errors import (ConversionError, DatasetFormatError, DatasetNotFoundError,
                     EmptySubsetError, InsufficientDataError, MissingColumnError,
                     PipelineError)

__all__ = ["run_pipeline", "load_summary", "PipelineError"]


# ----------------------------------------------------------------------------
# Stage 1: Load
# ----------------------------------------------------------------------------
def locate_dataset(filename=None):
    """Return the path of the approved dataset or explain how to obtain it."""
    path = C.DATA_RAW_DIR / (filename or C.DATASET_FILENAME)
    if not path.is_file():
        raise DatasetNotFoundError(
            f"Dataset file 'data/raw/{path.name}' was not found. Download it from "
            f"{C.DATASET_URL} and place it in the data/raw folder (see README.md), "
            "then run the analysis again."
        )
    return path


def load_dataset(path):
    """Read the CSV as text (so conversion failures can be counted) and find the columns."""
    try:
        raw = pd.read_csv(path, dtype=str, skipinitialspace=True)
    except pd.errors.EmptyDataError:
        raise DatasetFormatError(f"'{path.name}' is empty.") from None
    except (pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise DatasetFormatError(f"'{path.name}' could not be read as a CSV table ({exc}).") from None
    if raw.shape[1] < 2 or len(raw) == 0:
        raise DatasetFormatError(
            f"'{path.name}' needs at least two columns (time and frequency) and one row; "
            f"found {raw.shape[1]} column(s) and {len(raw)} row(s)."
        )
    lowered = {str(c).strip().lower(): c for c in raw.columns}
    time_col = next((lowered[c] for c in C.TIME_COLUMN_CANDIDATES if c in lowered), None)
    freq_col = next((lowered[c] for c in C.FREQ_COLUMN_CANDIDATES if c in lowered), None)
    method = "by column name"
    if time_col is None or freq_col is None:
        remaining = [c for c in raw.columns if c not in (time_col, freq_col)]
        if time_col is None and remaining:
            time_col = remaining.pop(0)
        if freq_col is None and remaining:
            freq_col = remaining.pop(0)
        method = "by position (first column = time, second = frequency)"
    if time_col is None or freq_col is None:
        raise MissingColumnError(
            f"Required columns (timestamp and frequency) not found. Columns present: {list(raw.columns)}."
        )
    info = {"time_column": str(time_col), "frequency_column": str(freq_col),
            "detection": method, "columns_present": [str(c) for c in raw.columns]}
    return raw, info


# ----------------------------------------------------------------------------
# Stage 2: Standardize
# ----------------------------------------------------------------------------
def _parse_time(series):
    for label, kwargs in (("ISO 8601", {"format": "ISO8601"}), ("day-first", {"dayfirst": True})):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                parsed = pd.to_datetime(series, errors="coerce", **kwargs)
            except (ValueError, TypeError):
                continue
        if parsed.notna().mean() > 0.5:
            if getattr(parsed.dt, "tz", None) is not None:
                parsed = parsed.dt.tz_convert("UTC").dt.tz_localize(None)
            return parsed, label
    raise ConversionError("More than half of the timestamps could not be converted to dates. "
                          "Check the date format of the time column.")


def standardize(raw, cols):
    """Convert time to datetime and frequency to float; record every conversion failure."""
    time_raw, freq_raw = raw[cols["time_column"]], raw[cols["frequency_column"]]
    timestamps, fmt = _parse_time(time_raw)
    freq = pd.to_numeric(freq_raw, errors="coerce")
    blank_freq = freq_raw.isna() | (freq_raw.str.strip() == "")
    info = {
        "rows_read": int(len(raw)),
        "time_format_used": fmt,
        "timestamp_conversion_failures": int((timestamps.isna() & time_raw.notna()).sum()),
        "frequency_conversion_failures": int((freq.isna() & ~blank_freq).sum()),
        "frequency_blank_or_nan": int((freq.isna() & blank_freq).sum()),
        "unit_note": "Frequency is already in hertz (Hz); no unit conversion was needed.",
    }
    if info["frequency_conversion_failures"] > 0.5 * len(raw):
        raise ConversionError("More than half of the frequency values are not numbers. "
                              "Check that the frequency column was detected correctly.")
    df = pd.DataFrame({"timestamp": timestamps, "frequency_hz": freq})
    return df, info


# ----------------------------------------------------------------------------
# Stage 3: Filter (the approved unique filter)
# ----------------------------------------------------------------------------
def apply_filter(df):
    """Condition 1: date range. Condition 2: the two time-of-day windows (the groups)."""
    start = pd.Timestamp(C.FILTER_START)
    end = pd.Timestamp(C.FILTER_END) + pd.Timedelta(days=1)
    in_range = df["timestamp"].ge(start) & df["timestamp"].lt(end)
    after_date = df.loc[in_range].copy()
    counts = {"after_date_range": int(len(after_date))}
    if after_date.empty:
        raise EmptySubsetError(
            f"No observations fall between {C.FILTER_START} and {C.FILTER_END}. Check that the dataset "
            "file covers these dates, or edit FILTER_START / FILTER_END in analysis/config.py."
        )
    hours = after_date["timestamp"].dt.hour.to_numpy()
    conditions = [(hours >= h0) & (hours < h1) for h0, h1 in C.GROUPS.values()]
    group = np.select(conditions, list(C.GROUPS.keys()), default="")
    after_date["group"] = group
    filtered = after_date.loc[group != ""].copy()
    counts["after_time_windows"] = int(len(filtered))
    counts["per_group"] = {g: int((filtered["group"] == g).sum()) for g in C.GROUPS}
    if filtered.empty:
        raise EmptySubsetError("The time-of-day windows retained no observations.")
    return filtered, counts


# ----------------------------------------------------------------------------
# Stage 4: Clean
# ----------------------------------------------------------------------------
def clean(df):
    """Remove missing/duplicate/invalid rows (counted) and derive the analysis variables.

    Rules (all documented in the application):
    * Missing frequency values are removed, not interpolated, because filling a measured
      physical quantity would create observations that were never measured.
    * Duplicates: a second reading for the same timestamp is removed (one reading per second).
    * Invalid: readings outside VALID_RANGE_HZ are physically implausible for a 50 Hz grid.
    * Outliers are FLAGGED by the IQR rule but kept.
    """
    info = {"rows_in": int(len(df))}
    missing = df["frequency_hz"].isna() | df["timestamp"].isna()
    info["missing_removed"] = int(missing.sum())
    df = df.loc[~missing]

    duplicated = df.duplicated(subset=["timestamp"], keep="first")
    info["duplicates_removed"] = int(duplicated.sum())
    df = df.loc[~duplicated]

    lo, hi = C.VALID_RANGE_HZ
    invalid = ~df["frequency_hz"].between(lo, hi)
    info["invalid_removed"] = int(invalid.sum())
    info["valid_range_hz"] = [lo, hi]
    df = df.loc[~invalid].sort_values("timestamp", kind="stable").reset_index(drop=True)

    df["deviation_mhz"] = (df["frequency_hz"] - C.NOMINAL_HZ) * 1000.0
    seconds = df["timestamp"].diff().dt.total_seconds()
    change_mhz = df["frequency_hz"].diff() * 1000.0
    df["rocof_mhz_s"] = np.where(seconds == 1.0, change_mhz / seconds, np.nan)

    info["rows_out"] = int(len(df))
    info["per_group"] = {g: int((df["group"] == g).sum()) for g in C.GROUPS}
    if len(df) < C.MIN_ROWS_REQUIRED:
        raise InsufficientDataError(
            f"Only {len(df)} valid observations remain after cleaning; at least {C.MIN_ROWS_REQUIRED} are required."
        )
    for g, n in info["per_group"].items():
        if n < C.MIN_ROWS_PER_GROUP:
            raise InsufficientDataError(
                f"Group '{g}' has only {n} valid observations; at least {C.MIN_ROWS_PER_GROUP} are required."
            )
    return df, info


# ----------------------------------------------------------------------------
# Stage 5: Analyze
# ----------------------------------------------------------------------------
def analyze(df):
    """Compute the required statistics from the cleaned, filtered subset."""
    start_hours = {g: h0 for g, (h0, _h1) in C.GROUPS.items()}
    df["outlier_deviation"], _, _ = S.flag_outliers(df["deviation_mhz"])
    df["outlier_rocof"], _, _ = S.flag_outliers(df["rocof_mhz_s"])

    minute_tbl = S.window_table(df, "1min", start_hours, C.MIN_OBS_1MIN)
    ten_tbl = S.window_table(df, "10min", start_hours, C.MIN_OBS_10MIN)
    if minute_tbl.empty or ten_tbl.empty:
        raise InsufficientDataError("Too few complete 1-minute or 10-minute windows remain for the analysis.")

    stats = {
        "n_days": int(df["timestamp"].dt.normalize().nunique()),
        "overall": {
            "deviation_mhz": S.descriptive(df["deviation_mhz"], "frequency deviation"),
            "rocof_mhz_s": S.descriptive(df["rocof_mhz_s"], "rate of change of frequency"),
        },
        "outliers": {
            "deviation_mhz": S.outlier_summary(df["deviation_mhz"], "Frequency deviation (mHz)"),
            "rocof_mhz_s": S.outlier_summary(df["rocof_mhz_s"], "Rate of change (mHz/s)"),
        },
        "windows": {
            "one_minute_used": int(len(minute_tbl)), "one_minute_dropped": minute_tbl.attrs["dropped"],
            "ten_minute_used": int(len(ten_tbl)), "ten_minute_dropped": ten_tbl.attrs["dropped"],
        },
        "groups": {},
        "correlation": {"overall": S.correlation(ten_tbl["mean_dev"], ten_tbl["std_dev"]), "by_group": {}},
    }
    for g in C.GROUPS:
        sub = df[df["group"] == g]
        m1 = minute_tbl[minute_tbl["group"] == g]
        t10 = ten_tbl[ten_tbl["group"] == g]
        stats["groups"][g] = {
            "label": C.GROUP_LABELS[g],
            "days": int(sub["timestamp"].dt.normalize().nunique()),
            "deviation_mhz": S.descriptive(sub["deviation_mhz"], f"deviation ({g})"),
            "rocof_mhz_s": S.descriptive(sub["rocof_mhz_s"], f"rate of change ({g})"),
            "mean_abs_rocof_mhz_s": float(np.nanmean(np.abs(sub["rocof_mhz_s"].to_numpy()))),
            "volatility_1min": S.descriptive(m1["std_dev"], f"1-minute volatility ({g})"),
            "outliers_deviation": int(sub["outlier_deviation"].sum()),
            "outliers_rocof": int(sub["outlier_rocof"].sum()),
        }
        stats["correlation"]["by_group"][g] = S.correlation(t10["mean_dev"], t10["std_dev"])
    names = list(C.GROUPS)
    if len(names) >= 2:
        a, b = (stats["groups"][n] for n in names[:2])
        stats["comparison"] = {
            "groups": names[:2],
            "mean_deviation_difference_mhz": a["deviation_mhz"]["mean"] - b["deviation_mhz"]["mean"],
            "volatility_1min_mean_difference_mhz": a["volatility_1min"]["mean"] - b["volatility_1min"]["mean"],
            "volatility_1min_mean_ratio": (a["volatility_1min"]["mean"] / b["volatility_1min"]["mean"]
                                           if b["volatility_1min"]["mean"] else None),
            "std_ratio": a["deviation_mhz"]["std"] / b["deviation_mhz"]["std"] if b["deviation_mhz"]["std"] else None,
        }
    stats["interpretation"] = S.interpret(stats)
    return stats, minute_tbl, ten_tbl


# ----------------------------------------------------------------------------
# Stage 6: Visualize
# ----------------------------------------------------------------------------
def visualize(df, minute_tbl, ten_tbl, stats):
    """Create 3 static graphs and 2 playable animations from the same analysis data."""
    for folder in (C.OUT_STATIC, C.OUT_ANIM):
        folder.mkdir(parents=True, exist_ok=True)
    V.plot_histogram(df, C.OUT_STATIC / "fig1_deviation_histogram.png")
    V.plot_boxplot(minute_tbl, C.OUT_STATIC / "fig2_volatility_boxplot.png")
    V.plot_scatter(ten_tbl, stats["correlation"]["overall"], C.OUT_STATIC / "fig3_deviation_vs_volatility.png")
    V.animate_cumulative_histogram(df, C.OUT_ANIM / "anim1_cumulative_histogram.html")
    V.animate_daily_traces(minute_tbl, C.OUT_ANIM / "anim2_daily_traces.html")
    figures = [
        {"file": "fig1_deviation_histogram.png", "title": "Figure 1. Distribution of frequency deviation",
         "question": "How is the frequency deviation from 50 Hz distributed in each demand window?",
         "units": "mHz (1 mHz = 0.001 Hz)", "text": stats["interpretation"]["distribution"]},
        {"file": "fig2_volatility_boxplot.png", "title": "Figure 2. 1-minute volatility by group",
         "question": "Is short-term volatility different between the peak and overnight windows?",
         "units": "mHz (sample std of the 1-second deviations inside each minute)", "text": stats["interpretation"]["groups"]},
        {"file": "fig3_deviation_vs_volatility.png", "title": "Figure 3. Mean deviation versus volatility",
         "question": "Are windows with a lower or higher mean frequency also more volatile?",
         "units": "mHz, 10-minute windows", "text": stats["interpretation"]["correlation"]},
    ]
    animations = [
        {"file": "anim1_cumulative_histogram.html", "title": "Animation 1. Cumulative distribution, day by day",
         "frame": "Each frame adds one more calendar day of one-second data. The histograms use a fixed x-axis "
                  "(mHz) and fixed y-axis (probability density) so frames are comparable.",
         "reveals": "How quickly the shape of each group's distribution settles as more days accumulate, and "
                    "whether the two windows keep different spreads."},
        {"file": "anim2_daily_traces.html", "title": "Animation 2. Daily 1-minute traces",
         "frame": "Each frame is one calendar day. The coloured line is that day's 1-minute mean deviation (mHz) "
                  "inside the window; grey lines are earlier days. The y-axis is fixed for all frames.",
         "reveals": "How individual days differ from each other and how wide the day-to-day band is in each window."},
    ]
    return figures, animations


# ----------------------------------------------------------------------------
# Stage 8: Export
# ----------------------------------------------------------------------------
def _jsonable(obj):
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        return None if np.isnan(obj) else float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    return obj


def export_results(df, stats, summary):
    for folder in (C.DATA_CLEAN_DIR, C.OUT_TABLES):
        folder.mkdir(parents=True, exist_ok=True)
    out = df[["timestamp", "group", "frequency_hz", "deviation_mhz", "rocof_mhz_s",
              "outlier_deviation", "outlier_rocof"]].copy()
    out["outlier_deviation"] = out["outlier_deviation"].astype(int)
    out["outlier_rocof"] = out["outlier_rocof"].astype(int)
    out.to_csv(C.DATA_CLEAN_DIR / "cleaned_subset.csv", index=False, float_format="%.4f")

    rows = []
    for g, d in stats["groups"].items():
        for var in ("deviation_mhz", "rocof_mhz_s", "volatility_1min"):
            rows.append({"group": g, "variable": var, **d[var]})
    for var in ("deviation_mhz", "rocof_mhz_s"):
        rows.append({"group": "All", "variable": var, **stats["overall"][var]})
    pd.DataFrame(rows).to_csv(C.OUT_TABLES / "group_statistics.csv", index=False)

    flow = pd.DataFrame(summary["row_flow"], columns=["stage", "rows"])
    flow.to_csv(C.OUT_TABLES / "cleaning_summary.csv", index=False)

    corr_rows = [{"scope": "All", **stats["correlation"]["overall"]}]
    corr_rows += [{"scope": g, **c} for g, c in stats["correlation"]["by_group"].items()]
    pd.DataFrame(corr_rows).to_csv(C.OUT_TABLES / "correlation.csv", index=False)

    with open(C.SUMMARY_FILE, "w", encoding="utf-8") as fh:
        json.dump(_jsonable(summary), fh, indent=2)


def load_summary():
    """Return the cached results dictionary, or None if no analysis has been run yet."""
    try:
        with open(C.SUMMARY_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


# ----------------------------------------------------------------------------
# Orchestrator
# ----------------------------------------------------------------------------
def _filter_id():
    payload = json.dumps([C.DATASET_FILENAME, C.FILTER_START, C.FILTER_END, C.GROUPS, C.VALID_RANGE_HZ], sort_keys=True)
    return hashlib.sha1(payload.encode()).hexdigest()[:10]


def run_pipeline():
    """Run all stages on the approved dataset and return the summary dictionary."""
    timings = {}
    t_start = time.perf_counter()

    def timed(name, func, *args):
        t0 = time.perf_counter()
        result = func(*args)
        timings[name] = round(time.perf_counter() - t0, 3)
        return result

    path = locate_dataset()
    raw, cols = timed("1_load", load_dataset, path)
    df, conv = timed("2_standardize", standardize, raw, cols)
    del raw
    filtered, filt_counts = timed("3_filter", apply_filter, df)
    cleaned, clean_info = timed("4_clean", clean, filtered)
    stats, minute_tbl, ten_tbl = timed("5_analyze", analyze, cleaned)
    figures, animations = timed("6_visualize", visualize, cleaned, minute_tbl, ten_tbl, stats)

    row_flow = [
        ["Rows read from file", conv["rows_read"]],
        ["Valid timestamps", conv["rows_read"] - conv["timestamp_conversion_failures"]],
        [f"After date filter ({C.FILTER_START} to {C.FILTER_END})", filt_counts["after_date_range"]],
        ["After time-window filter (both groups)", filt_counts["after_time_windows"]],
        ["After removing missing values", filt_counts["after_time_windows"] - clean_info["missing_removed"]],
        ["After removing duplicate timestamps",
         filt_counts["after_time_windows"] - clean_info["missing_removed"] - clean_info["duplicates_removed"]],
        ["Final analysed rows (after removing invalid readings)", clean_info["rows_out"]],
    ]
    preview = cleaned[["timestamp", "group", "frequency_hz", "deviation_mhz", "rocof_mhz_s"]].head(C.PREVIEW_ROWS).copy()
    preview["timestamp"] = preview["timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")

    summary = {
        "meta": {
            "title": C.PROJECT_TITLE, "topic_id": C.TOPIC_ID, "dataset_source": C.DATASET_SOURCE,
            "dataset_file": path.name, "dataset_url": C.DATASET_URL, "dataset_license": C.DATASET_LICENSE,
            "dataset_file_bytes": path.stat().st_size, "filter_id": _filter_id(),
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "research_question": C.RESEARCH_QUESTION,
        },
        "filter": {
            "start": C.FILTER_START, "end": C.FILTER_END, "n_days": stats["n_days"],
            "groups": {g: {"label": C.GROUP_LABELS[g], "start_hour": h0, "end_hour": h1} for g, (h0, h1) in C.GROUPS.items()},
            "order": "1) date range, 2) time-of-day windows (applied before cleaning), "
                     "3) missing / duplicate / invalid-range removal (cleaning).",
        },
        "columns": cols,
        "conversion": conv,
        "filter_counts": filt_counts,
        "cleaning": clean_info,
        "row_flow": row_flow,
        "stats": stats,
        "figures": figures,
        "animations": animations,
        "preview": preview.round(3).to_dict(orient="records"),
        "timings": {**timings, "total_s": round(time.perf_counter() - t_start, 3)},
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(),
                        "numpy": np.__version__, "pandas": pd.__version__, "matplotlib": matplotlib.__version__},
        "conventions": {
            "variance_std": "Sample statistics (ddof = 1); variance has squared units (mHz squared).",
            "skewness": "Fisher-Pearson moment coefficient g1 = m3 / m2^1.5.",
            "correlation": "Pearson r (linear) and Spearman rho (rank), on 10-minute windows.",
            "rocof": "Rate of change = (f[t] - f[t-1]) in mHz per second, only between consecutive seconds.",
            "volatility": "Sample standard deviation of the one-second deviations within each window.",
            "outliers": f"IQR rule, {C.IQR_FACTOR} x IQR beyond Q1 / Q3; flagged only, not removed.",
        },
    }
    export_results(cleaned, stats, summary)
    summary["timings"]["total_s"] = round(time.perf_counter() - t_start, 3)
    summary["timings"]["7_present"] = "rendered by the Flask views"
    summary["timings"]["8_export"] = "included in total"
    with open(C.SUMMARY_FILE, "w", encoding="utf-8") as fh:
        json.dump(_jsonable(summary), fh, indent=2)
    return summary
