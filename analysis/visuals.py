"""Static graphs (PNG) and playable data animations (self-contained HTML).

Only the object-oriented Matplotlib API is used (no pyplot), so the functions are
safe to call from a Flask request thread. Animations are exported with
`to_jshtml()`, which produces an HTML page with built-in Play / Pause / step
controls and needs no extra software such as ffmpeg.
"""
import re

import matplotlib

matplotlib.use("Agg")

import numpy as np
from matplotlib import rcParams
from matplotlib.animation import FuncAnimation
from matplotlib.figure import Figure

from . import config as C

rcParams["animation.embed_limit"] = 80  # MB of embedded frames allowed per animation

GROUPS = list(C.GROUPS.keys())


def _label(group):
    return C.GROUP_LABELS.get(group, group)


def _color(group):
    return C.GROUP_COLORS.get(group, "#444444")


def plot_histogram(df, path):
    """Static graph 1: distribution of frequency deviation for each group."""
    fig = Figure(figsize=(8, 4.8), layout="constrained")
    ax = fig.subplots()
    lo, hi = np.percentile(df["deviation_mhz"], [0.1, 99.9])
    bins = np.linspace(lo, hi, 70)
    for g in GROUPS:
        x = df.loc[df["group"] == g, "deviation_mhz"].to_numpy()
        ax.hist(x, bins=bins, density=True, alpha=0.55, color=_color(g),
                label=f"{_label(g)} (n = {x.size:,})")
        ax.axvline(np.mean(x), color=_color(g), linestyle="--", linewidth=1.4)
    ax.set_xlabel("Frequency deviation from 50 Hz (mHz)")
    ax.set_ylabel("Probability density (per mHz)")
    ax.set_title("Distribution of frequency deviation by demand window")
    ax.legend(title="Group (dashed line = mean)", frameon=False)
    ax.grid(alpha=0.25)
    fig.text(0.99, 0.005, "x-axis limited to the 0.1th-99.9th percentile", ha="right", fontsize=7, color="#555")
    fig.savefig(path, dpi=150)


def plot_boxplot(minute_tbl, path):
    """Static graph 2: boxplot of 1-minute volatility (sample std) by group."""
    fig = Figure(figsize=(7, 4.8), layout="constrained")
    ax = fig.subplots()
    data = [minute_tbl.loc[minute_tbl["group"] == g, "std_dev"].to_numpy() for g in GROUPS]
    box = ax.boxplot(data, patch_artist=True, widths=0.55, showmeans=True,
                     flierprops={"marker": ".", "markersize": 3, "alpha": 0.4})
    for patch, g in zip(box["boxes"], GROUPS):
        patch.set_facecolor(_color(g))
        patch.set_alpha(0.6)
    ax.set_xticks(range(1, len(GROUPS) + 1), [f"{_label(g)}\n(n = {len(d):,} min)" for g, d in zip(GROUPS, data)])
    ax.set_ylabel("1-minute volatility: std of deviation (mHz)")
    ax.set_title("Short-term frequency volatility by demand window")
    ax.grid(axis="y", alpha=0.25)
    fig.text(0.99, 0.005, "triangle = mean, line = median, dots = IQR-rule outliers", ha="right", fontsize=7, color="#555")
    fig.savefig(path, dpi=150)


def plot_scatter(ten_tbl, corr, path):
    """Static graph 3: 10-minute mean deviation versus 10-minute volatility."""
    fig = Figure(figsize=(8, 4.8), layout="constrained")
    ax = fig.subplots()
    for g in GROUPS:
        sub = ten_tbl[ten_tbl["group"] == g]
        ax.scatter(sub["mean_dev"], sub["std_dev"], s=14, alpha=0.6, color=_color(g),
                   label=f"{_label(g)} (n = {len(sub):,})")
    if corr["slope"] is not None:
        xs = np.linspace(ten_tbl["mean_dev"].min(), ten_tbl["mean_dev"].max(), 50)
        ax.plot(xs, corr["slope"] * xs + corr["intercept"], color="#222", linewidth=1.3, label="Least-squares line (all windows)")
    if corr["pearson"] is not None:
        ax.set_title(f"Mean deviation vs volatility (Pearson r = {corr['pearson']:+.3f}, Spearman rho = {corr['spearman']:+.3f})")
    else:
        ax.set_title("Mean deviation vs volatility (correlation undefined)")
    ax.set_xlabel("10-minute mean frequency deviation (mHz)")
    ax.set_ylabel("10-minute volatility: std of deviation (mHz)")
    ax.legend(frameon=False)
    ax.grid(alpha=0.25)
    fig.savefig(path, dpi=150)


# Matplotlib's HTML player draws its buttons with Font Awesome icons loaded from a CDN.
# Without internet the buttons would be blank, so they are replaced by plain-text labels.
_BUTTON_LABELS = {
    "fa fa-minus": "Slower", "fa fa-fast-backward": "First", "fa fa-step-backward": "Prev",
    "fa fa-play fa-flip-horizontal": "Reverse", "fa fa-pause": "Pause", "fa fa-play": "Play",
    "fa fa-step-forward": "Next", "fa fa-fast-forward": "Last", "fa fa-plus": "Faster",
}


def _write_animation(anim, path, title):
    body = anim.to_jshtml()
    body = re.sub(r'<link rel="stylesheet"\s+href="https://[^"]*font-awesome[^"]*">', "", body)
    for icon_class, text in _BUTTON_LABELS.items():
        body = body.replace(f'<i class="{icon_class}"></i>', text)
    page = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{title}</title><meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<style>body{font-family:'Segoe UI',Arial,sans-serif;margin:0;padding:8px;background:#fff;color:#222}"
        ".anim-note{font-size:13px;margin:6px 0 8px}"
        "button{padding:5px 12px;margin:2px;border:1px solid #888;border-radius:4px;background:#f1f1f1;cursor:pointer;font-size:13px}"
        "button:hover{background:#e0e0e0}</style></head><body>"
        "<p class='anim-note'>Use the Play and Pause buttons below the plot. Slower / Faster change the speed.</p>"
        f"{body}</body></html>"
    )
    path.write_text(page, encoding="utf-8")


def animate_cumulative_histogram(df, path):
    """Animation 1: histogram of deviation that accumulates one day per frame."""
    days = np.sort(df["timestamp"].dt.normalize().unique())
    lo, hi = np.percentile(df["deviation_mhz"], [0.1, 99.9])
    edges = np.linspace(lo, hi, 61)
    width = edges[1] - edges[0]
    per_day = {g: [] for g in GROUPS}
    for g in GROUPS:
        sub = df[df["group"] == g]
        sub_days = sub["timestamp"].dt.normalize().to_numpy()
        values = sub["deviation_mhz"].to_numpy()
        for d in days:
            counts, _ = np.histogram(values[sub_days == d], bins=edges)
            per_day[g].append(counts)
    cumulative = {g: np.cumsum(np.array(per_day[g]), axis=0) for g in GROUPS}
    densities = {g: cumulative[g] / (cumulative[g].sum(axis=1, keepdims=True).clip(min=1) * width) for g in GROUPS}
    ymax = 1.1 * max(d.max() for d in densities.values())
    centres = (edges[:-1] + edges[1:]) / 2

    fig = Figure(figsize=(8, 4.8), dpi=90, layout="constrained")
    ax = fig.subplots()

    def update(k):
        ax.clear()
        for g in GROUPS:
            ax.bar(centres, densities[g][k], width=width, alpha=0.55, color=_color(g),
                   label=f"{_label(g)} (n = {int(cumulative[g][k].sum()):,} s)")
        ax.set_xlim(lo, hi)
        ax.set_ylim(0, ymax)
        ax.set_xlabel("Frequency deviation from 50 Hz (mHz)")
        ax.set_ylabel("Probability density (per mHz)")
        day = np.datetime_as_string(days[k], unit="D")
        ax.set_title(f"Cumulative distribution through {day} (day {k + 1} of {len(days)})")
        ax.legend(frameon=False, loc="upper right")
        ax.grid(alpha=0.25)

    anim = FuncAnimation(fig, update, frames=len(days), interval=700)
    _write_animation(anim, path, "Cumulative frequency deviation by day")


def animate_daily_traces(minute_tbl, path):
    """Animation 2: one day per frame; the current day's 1-minute trace over earlier days."""
    days = np.sort(minute_tbl["day"].unique())
    y_lo, y_hi = np.percentile(minute_tbl["mean_dev"], [0.5, 99.5])
    pad = 0.1 * (y_hi - y_lo)
    y_lo, y_hi = y_lo - pad, y_hi + pad

    fig = Figure(figsize=(8, 5.4), dpi=90, layout="constrained")
    axes = fig.subplots(len(GROUPS), 1)
    axes = np.atleast_1d(axes)
    series = {g: {d: minute_tbl[(minute_tbl["group"] == g) & (minute_tbl["day"] == d)] for d in days} for g in GROUPS}

    def update(k):
        for ax, g in zip(axes, GROUPS):
            ax.clear()
            for j in range(k):
                s = series[g][days[j]]
                ax.plot(s["minute_in_window"], s["mean_dev"], color="#999999", alpha=0.25, linewidth=0.8)
            s = series[g][days[k]]
            ax.plot(s["minute_in_window"], s["mean_dev"], color=_color(g), linewidth=1.6)
            h0, h1 = C.GROUPS[g]
            ax.set_xlim(0, (h1 - h0) * 60)
            ax.set_ylim(y_lo, y_hi)
            ax.axhline(0, color="#333", linewidth=0.6)
            ax.set_ylabel("Deviation (mHz)")
            ax.set_title(_label(g), fontsize=9, loc="left")
            ax.grid(alpha=0.25)
        axes[-1].set_xlabel("Minutes since window start (1-minute mean frequency deviation)")
        day = np.datetime_as_string(days[k], unit="D")
        fig.suptitle(f"Day {k + 1} of {len(days)}: {day} (grey = earlier days)", fontsize=11)

    anim = FuncAnimation(fig, update, frames=len(days), interval=900)
    _write_animation(anim, path, "Daily 1-minute frequency traces")
