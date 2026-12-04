#!/usr/bin/env python3
"""
make_revision_schematics.py -- two schematic figures for the revision:
figR0_problem.png   the studied problem: a deployed detector decays unless re-trained, and every
                    re-training has a footprint; the decision is the cadence under the label pipeline
figR6_flowchart.png the evaluation pipeline, window by window, from the stream to the per-gateway-year
                    figures (Equation (1)) and the on-device conversion

    python tools/make_revision_schematics.py --results results_revision --out analysis_revision/figures
"""
from __future__ import annotations
import os
import json
import glob
import argparse
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

plt.rcParams.update({"font.size": 8, "figure.dpi": 150})
BLUE, ORANGE, GREEN, GREY, PINK = "#0072B2", "#E69F00", "#009E73", "#777777", "#CC79A7"


def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, f"{name}.{ext}"), dpi=600 if ext == "png" else None, bbox_inches="tight")
    plt.close(fig); print("  wrote", name)


def box(ax, x, y, w, h, title, lines=(), fc="#eef4fb", ec=BLUE, fs=6.6, tfs=7.4, lh=None, th=None):
    """lh: line height and th: title height, in axis units (axes are 0-100)."""
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=fc, ec=ec, lw=1.1))
    ax.text(x + w / 2, y + h - 1.2, title, ha="center", va="top", fontsize=tfs, fontweight="bold", color=ec)
    n = max(len(lines), 1)
    th = th if th is not None else h * 0.22
    lh = lh if lh is not None else (h - th - 1.5) / n
    for i, ln in enumerate(lines):
        ax.text(x + 1.6, y + h - th - lh * i - 0.8, ln, ha="left", va="top", fontsize=fs)


def arrow(ax, x0, y0, x1, y1, label=None, color="#444", ls="-", lfs=6.8, dy=1.2):
    ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>", mutation_scale=11, lw=1.1, color=color, ls=ls))
    if label:
        ax.text((x0 + x1) / 2, (y0 + y1) / 2 + dy, label, ha="center", va="bottom", fontsize=lfs, color=color)


def fig_problem(results, out):
    """Left: per-window F1 of the never-re-trained and the every-window edge tree on the 2017 stream
    (seed 42), with the label delay curve. Right: the decision and its footprint."""
    f_static = glob.glob(os.path.join(results, "cic2017", "family", "replay_base_tree_cap_static_s42.json"))[0]
    f_every = glob.glob(os.path.join(results, "cic2017", "family", "replay_base_tree_cap_every_1_s42.json"))[0]
    f_delay = glob.glob(os.path.join(results, "cic2017", "labels", "replay_delay2_tree_cap_every_1_s42.json"))[0]
    pw = {k: json.load(open(f))["per_window"] for k, f in (("never", f_static), ("every window", f_every), ("every window, labels 2 windows late", f_delay))}
    fig = plt.figure(figsize=(7.4, 3.0))
    ax = fig.add_axes([0.07, 0.17, 0.42, 0.72])
    styles = {"never": (GREY, ":"), "every window": (BLUE, "-"), "every window, labels 2 windows late": (BLUE, "--")}
    for k in ["every window", "every window, labels 2 windows late", "never"]:
        rows = pw[k]
        w = [r["window"] for r in rows]; f1 = [r["f1"] for r in rows]
        c, ls = styles[k]
        ax.plot(w, f1, color=c, ls=ls, lw=2.0 if k == "never" else 1.5, zorder=3 if k == "never" else 2,
                label=f"re-trained {k}" if k != "never" else "never re-trained")
    ax.axvspan(-0.5, 15.5, color="#f0f0f0", zorder=0); ax.text(7.5, 0.93, "initial training\n(2 capture days)", ha="center", fontsize=7, color="#555")
    ax.set_xlabel("flow-count window of the CIC-IDS2017 stream (seed 42)"); ax.set_ylabel("F1 on the window")
    ax.set_ylim(0, 1.02); ax.set_xlim(-0.5, 39.5); ax.legend(fontsize=6.3, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3, frameon=False)
    ax.set_title("(a) without re-training, the detector stops detecting", fontsize=8, loc="left", fontweight="bold")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    # right: schematic
    bx = fig.add_axes([0.52, 0.02, 0.48, 0.96]); bx.axis("off"); bx.set_xlim(0, 100); bx.set_ylim(0, 100)
    bx.text(0, 98, "(b) what each re-training costs, and what decides it", fontsize=8, fontweight="bold", va="top")
    box(bx, 2, 62, 44, 26, "re-training event", ["CPU time on the gateway", "model bytes across the boundary", "raw flows exported (centralised)", "ledger records anchored"], fc="#fdf3e3", ec="#C8780A")
    box(bx, 54, 62, 44, 26, "footprint per gateway-year", ["kWh and kg CO2e (Equations (1), (3))", "GB of traffic and storage", "against the gateway's idle draw", "measured on a Pi 4 (Section 3.10)"], fc="#eaf7f0", ec="#1B7F4F")
    arrow(bx, 46.5, 75, 53.5, 75)
    box(bx, 2, 14, 96, 40, "the decision: when to re-train", [
        "clock: every 1 to 8 windows; label-free drift trigger, with clock fallback",
        "constraint: labels arrive late, partially, or only for alerted flows (Section 3.8)",
        "constraint: districts are unequal and their number varies (Section 3.9)",
        "question: which cadence keeps detection, at what footprint, under them"],
        fc="#eef4fb", ec=BLUE)
    arrow(bx, 24, 54.5, 24, 61.5)
    save(fig, out, "figR0_problem")


def fig_flowchart(out):
    fig, ax = plt.subplots(figsize=(7.4, 3.9)); ax.axis("off"); ax.set_xlim(0, 100); ax.set_ylim(0, 100)
    # row 1: stream -> score -> decide -> labels -> retrain
    fs = 5.9
    box(ax, 1, 70, 17, 26, "1  stream", ["capture as flow-count", "windows of 20,000", "flows; K districts,", "5 seeds"], fc="#f4f4f4", ec=GREY, fs=fs)
    box(ax, 21, 70, 17, 26, "2  score window t", ["current model predicts", "every flow (test, then", "train); F1, recall, FPR,", "per family, per district"], fc="#eef4fb", ec=BLUE, fs=fs)
    box(ax, 41, 70, 18, 26, "3  policy decides", ["clock: every 1/2/4/8;", "drift trigger (pooled or", "exchanged, Section 3.11);", "clock fallback; ADWIN,", "KSWIN, DDM"], fc="#eef4fb", ec=BLUE, fs=5.5)
    box(ax, 62, 70, 17, 26, "4  label queue", ["window w labelled", "after w + d; a random", "fraction; or alerted", "flows only (Section 3.8)"], fc="#fdf3e3", ec="#C8780A", fs=5.5)
    box(ax, 82, 70, 17, 26, "5  re-train", ["edge tree, edge MLP,", "FedAvg, LPRA, central;", "history capped at", "160,000 flows"], fc="#eaf7f0", ec="#1B7F4F", fs=fs)
    for x0, x1 in ((18.4, 20.6), (38.4, 40.6), (59.4, 61.6), (79.4, 81.6)):
        arrow(ax, x0, 83, x1, 83)
    # loop back
    ax.add_patch(FancyArrowPatch((90, 69.5), (90, 60), arrowstyle="-", lw=1.1, color="#444"))
    ax.add_patch(FancyArrowPatch((90, 60), (29.5, 60), arrowstyle="-", lw=1.1, color="#444"))
    arrow(ax, 29.5, 60, 29.5, 69.3, label=None)
    ax.text(60, 61.2, "next window t + 1 (24 or 64 held-out windows per replay)", ha="center", fontsize=6.6, color="#444")
    # row 2: records -> annualise -> convert
    box(ax, 1, 20, 30, 30, "6  cost records per event", ["CPU-seconds (x86, one thread),", "bytes up / down / raw, ledger tx,", "trigger CPU; 720 + 1,130 replays", "(two captures, five seeds)"], fc="#f4f4f4", ec=GREY, fs=6.4)
    box(ax, 35, 20, 30, 30, "7  annualise, Equation (1)", ["city totals \u00d7 2,920 windows per", "year / n held-out windows / K;", "observed-period figures kept", "alongside (Section 4.13)"], fc="#eef4fb", ec=BLUE, fs=6.4)
    box(ax, 69, 20, 30, 30, "8  convert with measured board", ["Raspberry Pi 4: J per refit, per", "MLP update, per inference, idle W", "(Section 3.10); three accounting", "conventions (Section 4.12)"], fc="#eaf7f0", ec="#1B7F4F", fs=6.4)
    arrow(ax, 31.4, 35, 34.6, 35); arrow(ax, 65.4, 35, 68.6, 35)
    arrow(ax, 90, 69.5, 90, 53, label=None)
    ax.text(91.5, 57, "every event", fontsize=6.6, color="#444", ha="left")
    ax.add_patch(FancyArrowPatch((90, 53), (16, 53), arrowstyle="-", lw=1.1, color="#444"))
    arrow(ax, 16, 53, 16, 50.6)
    # outputs
    ax.text(50, 12, "outputs: detection per window, per family and per district; kWh, kg CO2e, GB per gateway-year and per city-year;\n"
                    "paired differences between policies with 95 % intervals over seeds; levers and tender lines (Section 5)",
            ha="center", va="top", fontsize=7, color="#222")
    save(fig, out, "figR6_flowchart")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    fig_problem(a.results, a.out)
    fig_flowchart(a.out)


if __name__ == "__main__":
    main()
