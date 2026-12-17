"""Draw the README chart and the social preview from the headline scenario.

Outputs (assets/):
  incident-timeline-light.svg, incident-timeline-dark.svg, incident-timeline.png (light, 2x)
  social-preview.png (1280 x 640)

Usage: python scripts/make_chart.py   (needs matplotlib; see requirements-dev.txt)
"""
import sys
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dqlab.runner import run_scenario  # noqa: E402
from dqlab.scenarios import load_scenario  # noqa: E402

matplotlib.rcParams["svg.fonttype"] = "path"
matplotlib.rcParams["svg.hashsalt"] = "dqlab"  # stable SVG ids between runs
matplotlib.rcParams["font.family"] = "DejaVu Sans"

PALETTE = {
    "light": dict(surface="#FBFAF7", ink="#1B1F24", muted="#5B636D", grid="#E4E1DA",
                  accent="#0F766E", rust="#B4532A", neutral="#8A939C"),
    "dark": dict(surface="#1C2025", ink="#E9ECEF", muted="#A3ACB6", grid="#30363D",
                 accent="#2DD4BF", rust="#F08A5D", neutral="#7D8792"),
}
TITLE = "One incident, 06:15 to 06:25, and no repeat alert"


def series():
    result = run_scenario(load_scenario("missing_region_west"))
    result.pop("engine").conn.close()
    pts = []
    for s in result["steps"]:
        t = datetime.strptime(s["local_label"][:5], "%H:%M")
        regions = s["state"]["regions"]
        present = sum(v["present"] for v in regions.values())
        matching = sum(v["present"] and v["rows"] == v["expected_rows"] for v in regions.values())
        pts.append((t, present, matching, s))
    return pts


def draw(ax, c, pts, big=False):
    fs = 15 if big else 12.5
    t0, t1 = datetime(1900, 1, 1, 5, 35), datetime(1900, 1, 1, 6, 40)
    times = [p[0] for p in pts] + [t1]
    present = [p[1] for p in pts] + [pts[-1][1]]
    matching = [p[2] for p in pts] + [pts[-1][2]]
    opened = next(p[0] for p in pts if p[3]["action"] == "opened")
    resolved = next(p[0] for p in pts if p[3]["action"] == "resolved")

    ax.set_facecolor(c["surface"])
    ax.axvspan(opened, resolved, color=c["rust"], alpha=0.12, lw=0, hatch="///", ec=c["rust"])
    ax.text(opened + (resolved - opened) / 2, 4.55, "incident\nopen", ha="center", va="center",
            color=c["rust"], fontsize=fs - 1, fontweight="bold")
    for x in (datetime(1900, 1, 1, 6, 0), datetime(1900, 1, 1, 6, 15)):
        ax.axvline(x, color=c["muted"], lw=1, ls=(0, (3, 3)))
    ax.text(datetime(1900, 1, 1, 6, 0, 20), 0.35, "due 06:00\n+15 min grace", color=c["muted"], fontsize=fs - 2.5,
            va="bottom")

    ax.step(times, present, where="post", color=c["neutral"], lw=2.2, ls=(0, (5, 2)))
    ax.step(times, matching, where="post", color=c["accent"], lw=2.6)
    # Direct labels (identity is not carried by colour alone).
    ax.text(datetime(1900, 1, 1, 6, 21, 30), 3.45, "present", color=c["muted"], fontsize=fs - 1.5, ha="right")
    ax.text(datetime(1900, 1, 1, 6, 32, 30), 3.82, "present and\ncount matches", color=c["accent"], fontsize=fs - 1.5,
            ha="center", va="top")

    # Alerts: two, at open and at verified recovery.
    ax.plot([opened], [3], marker="v", ms=11, color=c["rust"], mec=c["surface"], mew=2, zorder=5)
    ax.plot([resolved], [4], marker="^", ms=11, color=c["accent"], mec=c["surface"], mew=2, zorder=5)
    ax.annotate("06:20 repeat marker:\nno new alert", xy=(datetime(1900, 1, 1, 6, 20), 3), xytext=(datetime(1900, 1, 1, 6, 3), 1.7),
                color=c["ink"], fontsize=fs - 2.5, ha="left",
                arrowprops=dict(arrowstyle="-", color=c["muted"], lw=1))

    ax.set_xlim(t0, t1)
    ax.set_ylim(0, 5.0)
    ax.set_yticks([0, 1, 2, 3, 4])
    ax.xaxis.set_major_locator(mdates.MinuteLocator(byminute=[35, 45, 0, 15, 25]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.set_xlabel("Local time on 17 Nov 2026 (EST)", color=c["muted"], fontsize=fs - 1.5)
    ax.set_ylabel("Regions (of 4)", color=c["muted"], fontsize=fs - 1.5)
    ax.tick_params(colors=c["muted"], labelsize=fs - 2, length=0)
    ax.grid(axis="y", color=c["grid"], lw=1)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(c["grid"])


def chart(theme, out, dpi=None):
    c = PALETTE[theme]
    fig, ax = plt.subplots(figsize=(7.2, 4.3), facecolor=c["surface"])
    draw(ax, c, series())
    fig.suptitle(TITLE, x=0.03, ha="left", y=0.97, color=c["ink"], fontsize=15, fontweight="bold")
    fig.text(0.03, 0.885, "Simulated morning, fictional business. West was missing at the 06:15 marker.",
             color=c["muted"], fontsize=10.5)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.82, bottom=0.15)
    fig.savefig(out, facecolor=c["surface"], dpi=dpi, metadata={"Date": None} if str(out).endswith(".svg") else None)
    plt.close(fig)


def social(out):
    c = PALETTE["light"]
    fig = plt.figure(figsize=(12.8, 6.4), dpi=100, facecolor=c["surface"])
    fig.text(0.05, 0.89, "data-quality-incident-lab", color=c["ink"], fontsize=30, fontweight="bold")
    fig.text(0.05, 0.825, "Replay late and incomplete loads; trace each incident to verified recovery.",
             color=c["muted"], fontsize=17)
    ax = fig.add_axes([0.08, 0.13, 0.88, 0.6])
    draw(ax, c, series(), big=True)
    fig.savefig(out, facecolor=c["surface"], dpi=100)
    plt.close(fig)


if __name__ == "__main__":
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    chart("light", assets / "incident-timeline-light.svg")
    chart("dark", assets / "incident-timeline-dark.svg")
    chart("light", assets / "incident-timeline.png", dpi=200)
    social(assets / "social-preview.png")
    for name in ("incident-timeline-light.svg", "incident-timeline-dark.svg", "incident-timeline.png", "social-preview.png"):
        print(f"assets/{name}")
