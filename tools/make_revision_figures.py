#!/usr/bin/env python3
"""
make_revision_figures.py -- figures for the revision, from the tables written by
tools/analyse_revision.py (same palette and conventions as make_sustain_figures.py).

    python tools/make_revision_figures.py --tables analysis_revision --out analysis_revision/figures

figR1_label_delay      stream F1 against label availability (delay 1/2/8, 50 % labels,
                       benign-by-default), edge tree and FedAvg, both datasets
figR2_heterogeneity    pooled and worst-district F1 against owner share and K
figR3_energy_measured  upkeep as a share of idle under the baseline assumptions and the
                       measured conventions, plus the full-history scenario
figR4_family_recall    per-family recall, edge tree every-window, both datasets
figR5_pi_power         the measured power trace by block (idle / tree / idle / MLP / ...)
"""
from __future__ import annotations
import os
import json
import argparse
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

COL = dict(tree_local="#0072B2", tree_cap="#56B4E9", mlp_local="#009E73", fedavg="#E69F00",
           lpra="#D55E00", central="#CC79A7")
MK = dict(tree_local="o", tree_cap="s", mlp_local="^", fedavg="D", lpra="v", central="P")
LAB = dict(tree_cap="Edge tree (1-day history)", mlp_local="Edge MLP (continual)", fedavg="FedAvg", lpra="LPRA",
           central="Centralised", tree_local="Edge tree (full history)")
POL = dict(every_1="every window", drift="drift trigger", drift_fb="drift trigger + daily fallback", every_8="daily",
           every_4="every 4")
DS = dict(cic2017="CIC-IDS2017", cic2018="CSE-CIC-IDS2018")
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.5,
                     "legend.frameon": False, "figure.dpi": 150})


def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, f"{name}.{ext}"), dpi=600 if ext == "png" else None, bbox_inches="tight")
    plt.close(fig); print("  wrote", name)


def fig_label_delay(T, out):
    t = pd.read_csv(os.path.join(T, "T2_label_availability.csv"))
    configs = ["base", "delay1", "delay2", "delay8", "rand50", "alert"]
    xl = ["0", "1", "2", "8", "50 %\nlabels", "benign-\nby-default"]
    xpos = [0, 1, 2, 3, 4.7, 6.0]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.0), sharey=True)
    for ax, ds in zip(axes, ["cic2017", "cic2018"]):
        for proto in ["tree_cap", "fedavg"]:
            for pol, ls in (("every_1", "-"), ("drift_fb", "--")):
                s = t[(t.dataset == ds) & (t.protocol == proto) & (t.policy == pol)].set_index("config").reindex(configs)
                ax.errorbar(xpos[:4], s.stream_f1.iloc[:4], yerr=s.stream_f1_ci.iloc[:4], color=COL[proto], ls=ls,
                            marker=MK[proto], ms=4, lw=1.4, capsize=2, label=f"{LAB[proto]}, {POL[pol]}")
                off = {"every_1": -0.12, "drift_fb": 0.12}[pol]
                ax.errorbar([x + off for x in xpos[4:]], s.stream_f1.iloc[4:], yerr=s.stream_f1_ci.iloc[4:], color=COL[proto],
                            ls="none", marker=MK[proto], ms=4, capsize=2, mfc=COL[proto] if pol == "every_1" else "white")
        ax.axvline(3.85, color="#bbbbbb", lw=0.8)
        ax.set_xticks(xpos); ax.set_xticklabels(xl, fontsize=7.5)
        ax.text(1.5, -0.2, "label delay (windows), complete labels", ha="center", fontsize=7.5, transform=ax.get_xaxis_transform())
        ax.text(5.35, -0.2, "immediate labels", ha="center", fontsize=7.5, transform=ax.get_xaxis_transform())
        ax.set_title(DS[ds], fontsize=9); ax.set_ylim(0, 1)
    axes[0].set_ylabel("stream F1 (held-out windows)")
    h, l = axes[1].get_legend_handles_labels()
    fig.legend(h, l, fontsize=6.8, ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.24), handlelength=3)
    save(fig, out, "figR1_label_delay")


def fig_heterogeneity(T, out):
    t = pd.read_csv(os.path.join(T, "T3_partition.csv"))
    fig, axes = plt.subplots(2, 2, figsize=(7.2, 5.4))
    for j, ds in enumerate(["cic2017", "cic2018"]):
        for proto in ["tree_cap", "mlp_local", "fedavg", "lpra"]:
            s = t[(t.dataset == ds) & (t.protocol == proto) & (t.policy == "every_1")].set_index("config")
            share = s.reindex(["dom50", "dom70", "dom90"])
            kk = s.reindex(["dom70", "k10", "k10fixed"])
            x = [0.5, 0.7, 0.9]
            axes[0, j].errorbar(x, share.stream_f1, yerr=share.stream_f1_ci, color=COL[proto], marker=MK[proto],
                                ms=4, lw=1.4, capsize=2, label=f"{LAB[proto]}: pooled")
            axes[0, j].errorbar(x, share.worst_district_f1, yerr=share.worst_district_f1_ci, color=COL[proto],
                                marker=MK[proto], ms=4, lw=1.0, ls=":", capsize=2, mfc="white", label=f"{LAB[proto]}: worst district")
            xk = [0, 1, 2]
            axes[1, j].errorbar(xk, kk.stream_f1, yerr=kk.stream_f1_ci, color=COL[proto], marker=MK[proto], ms=4, lw=1.4, capsize=2)
            axes[1, j].errorbar(xk, kk.worst_district_f1, yerr=kk.worst_district_f1_ci, color=COL[proto], marker=MK[proto],
                                ms=4, lw=1.0, ls=":", capsize=2, mfc="white")
        axes[0, j].set_title(DS[ds], fontsize=9); axes[0, j].set_xticks([0.5, 0.7, 0.9]); axes[0, j].set_xlim(0.42, 0.98)
        axes[0, j].set_xlabel("owner share of each attack family (K = 5)", fontsize=8)
        axes[1, j].set_xticks(xk); axes[1, j].set_xlim(-0.3, 2.3)
        axes[1, j].set_xticklabels(["K = 5\n32k flows\nper gw-day", "K = 10\n16k flows\nper gw-day", "K = 10\n32k flows\nper gw-day"], fontsize=7.2)
        for ax in axes[:, j]:
            ax.set_ylim(0, 1)
    axes[0, 0].set_ylabel("F1, every-window re-training"); axes[1, 0].set_ylabel("F1, every-window re-training")
    h, l = axes[0, 0].get_legend_handles_labels()
    fig.legend(h, l, fontsize=6.8, ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.07))
    fig.tight_layout()
    save(fig, out, "figR2_heterogeneity")


def fig_energy(T, out):
    t = pd.read_csv(os.path.join(T, "T4_energy_measured.csv"))
    fh = pd.read_csv(os.path.join(T, "T5b_full_history.csv"))
    variants = ["baseline", "measured_incremental", "measured_active", "measured_direct"]
    vl = ["baseline\n(5x, 3 W,\nidle 2.7 W)", "measured\nincremental\npower", "measured\nwhole\ndraw", "measured\nJ per\noperation"]
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.1), gridspec_kw=dict(width_ratios=[3, 1.5], wspace=0.55))
    ax = axes[0]
    protos = ["tree_cap", "mlp_local", "fedavg", "central"]
    w = 0.19
    for i, proto in enumerate(protos):
        s = t[(t.dataset == "cic2017") & (t.protocol == proto) & (t.policy == "every_1")].set_index("variant").reindex(variants)
        ax.bar(np.arange(len(variants)) + (i - 1.5) * w, s.upkeep_share_pct, width=w, color=COL[proto], label=LAB[proto] + ", every window")
    ax.axhline(1.0, color="#444", lw=0.8, ls="--"); ax.text(-0.45, 1.15, "1 % of idle", fontsize=7, ha="left", color="#444")
    ax.set_yscale("log"); ax.set_ylim(0.003, 60)
    ax.set_xticks(range(len(variants))); ax.set_xticklabels(vl, fontsize=7.2)
    ax.set_ylabel("upkeep, % of the gateway's idle electricity"); ax.set_title("CIC-IDS2017, capped learners", fontsize=9)
    ax.legend(fontsize=6.4, loc="upper left", ncol=2, handlelength=1.2, columnspacing=0.8)
    ax = axes[1]
    ax.barh(range(len(fh)), fh.share_of_idle_pct, color=["#9a9a9a"] + [COL["tree_local"]] * 4)
    ax.set_yticks(range(len(fh)))
    ax.set_yticklabels(["baseline", "x86 h \u00d7 3.75\nincremental", "x86 h \u00d7 3.75\nwhole draw", "Pi \u00b5s per flow\nincremental", "Pi \u00b5s per flow\nwhole draw"], fontsize=6.6)
    ax.invert_yaxis(); ax.set_xlabel("% of idle"); ax.set_title("full-history tree\n(144 CPU-h on x86 per gateway-year)", fontsize=8)
    for i, v in enumerate(fh.share_of_idle_pct):
        ax.text(v + 0.2, i, f"{v:.1f} %", va="center", fontsize=7)
    ax.set_xlim(0, 14)
    save(fig, out, "figR3_energy_measured")


FAMILY_NAMES = {"infilteration": "infiltration", "infiltration": "infiltration", "bot": "Bot", "ddos": "DDoS",
                "dos hulk": "DoS Hulk", "dos goldeneye": "DoS GoldenEye", "dos slowloris": "DoS Slowloris",
                "dos slowhttptest": "DoS Slowhttptest", "portscan": "PortScan", "ftp-patator": "FTP-Patator",
                "ssh-patator": "SSH-Patator", "web attack - brute force": "Web brute force", "web attack - xss": "Web XSS",
                "web attack - sql injection": "Web SQL injection", "heartbleed": "Heartbleed",
                "ddos attack - hoic": "DDoS HOIC", "ddos attacks - loic - http": "DDoS LOIC-HTTP", "ddos attack - loic - udp": "DDoS LOIC-UDP",
                "dos attacks - hulk": "DoS Hulk", "dos attacks - goldeneye": "DoS GoldenEye", "dos attacks - slowloris": "DoS Slowloris",
                "dos attacks - slowhttptest": "DoS Slowhttptest", "ftp-bruteforce": "FTP brute force", "ssh-bruteforce": "SSH brute force",
                "brute force - web": "Web brute force", "brute force - xss": "Web XSS", "sql injection": "SQL injection"}


def tidy_family(name):
    key = str(name).strip().lower().replace("\u2013", "-").replace("\u2014", "-")
    key = " ".join(key.split())
    return FAMILY_NAMES.get(key, str(name))


def fig_family(T, out):
    f = pd.read_csv(os.path.join(T, "T1_family_recall.csv"))
    fig, axes = plt.subplots(1, 2, figsize=(7.6, 4.0), gridspec_kw=dict(width_ratios=[1, 1], wspace=1.05))
    for ax, ds in zip(axes, ["cic2017", "cic2018"]):
        s = f[(f.dataset == ds) & (f.protocol == "tree_cap") & (f.policy == "every_1")].sort_values("n", ascending=True)
        d = f[(f.dataset == ds) & (f.protocol == "tree_cap") & (f.policy == "drift")].set_index("family").reindex(s.family)
        fb = f[(f.dataset == ds) & (f.protocol == "tree_cap") & (f.policy == "drift_fb")].set_index("family").reindex(s.family)
        y = np.arange(len(s)); h = 0.27
        ax.barh(y + h, s.recall, height=h, color=COL["tree_cap"], label="every window")
        ax.barh(y, fb.recall.values, height=h, color=COL["tree_cap"], alpha=0.7, hatch="////", edgecolor="white", lw=0, label="drift trigger + daily fallback")
        ax.barh(y - h, d.recall.values, height=h, color=COL["tree_cap"], alpha=0.4, label="drift trigger")
        ax.errorbar(s.recall, y + h, xerr=s.recall_ci, fmt="none", ecolor="#444", capsize=1.5, lw=0.7)
        ax.errorbar(fb.recall.values, y, xerr=fb.recall_ci.values, fmt="none", ecolor="#444", capsize=1.5, lw=0.7)
        ax.errorbar(d.recall.values, y - h, xerr=d.recall_ci.values, fmt="none", ecolor="#444", capsize=1.5, lw=0.7)
        ax.set_yticks(y); ax.set_yticklabels([f"{tidy_family(fam)}  (n = {int(round(n)):,})" for fam, n in zip(s.family, s.n)], fontsize=6.8)
        ax.set_xlim(0, 1.05); ax.set_xlabel("recall over the held-out windows"); ax.set_title(DS[ds] + ", edge tree", fontsize=9)
    h_, l_ = axes[1].get_legend_handles_labels()
    fig.legend(h_, l_, fontsize=7, ncol=3, loc="lower center", bbox_to_anchor=(0.5, -0.12))
    save(fig, out, "figR4_family_recall")


def fig_pi_power(pi_json, out):
    d = json.load(open(pi_json))
    b = pd.DataFrame(d["blocks"])
    t0 = b.start.min()
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    col = dict(idle="#9a9a9a", tree_refit=COL["tree_cap"], mlp_update=COL["mlp_local"], inference="#CC79A7")
    seen = set()
    for _, r in b.iterrows():
        lab = {"idle": "idle", "tree_refit": "tree refit (160,000 flows)", "mlp_update": "MLP update (one window)", "inference": "inference (one window)"}[r["name"]]
        ax.bar((r.start - t0) / 60, r.mean_power_w, width=(r.end - r.start) / 60, align="edge", color=col[r["name"]],
               label=None if lab in seen else lab); seen.add(lab)
    ax.axhline(d["idle_power_w"]["mean"], color="#444", lw=0.8, ls="--")
    ax.text(189, d["idle_power_w"]["mean"] + 0.07, f"idle {d['idle_power_w']['mean']:.2f} W", fontsize=7, color="#444", ha="right")
    ax.set_xlabel("minutes since start"); ax.set_ylabel("mean power of the block (W)"); ax.set_ylim(0, 3.5)
    ax.set_title("Raspberry Pi 4 Model B (4 GB), inline USB meter, 10-minute blocks, three repetitions", fontsize=8.5)
    ax.legend(fontsize=7, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.28))
    save(fig, out, "figR5_pi_power")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tables", required=True)
    ap.add_argument("--pi", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = a.out or os.path.join(a.tables, "figures")
    os.makedirs(out, exist_ok=True)
    fig_label_delay(a.tables, out)
    fig_heterogeneity(a.tables, out)
    fig_energy(a.tables, out)
    fig_family(a.tables, out)
    fig_pi_power(a.pi, out)


if __name__ == "__main__":
    main()
