#!/usr/bin/env python3
"""
analyse_revision.py -- tables for the revision from the replays in results_revision/,
the on-device energy measurement (tools/pi_bench.py output) and the 2018 window wall-clock
table (tools/window_times_2018.py output).

    python tools/analyse_revision.py --results results_revision --pi pi_meter_run1.json \
        --x86 results_revision/x86_bench.json --out analysis_revision

Every table is written as CSV into --out, and a short Markdown digest (README.md) lists the
headline numbers. Nothing here re-runs a replay; it only aggregates what the replays recorded.

Tables
    T1_family_recall       per-family recall, support, macro recall, worst-district F1 and false
                           alerts per gateway-day for the headline protocols and policies
    T2_label_availability  F1 and re-training counts under label delay (1, 2, 8 windows),
                           50 % random labels and benign-by-default labels
    T3_partition           owner share 0.5 / 0.7 / 0.9 and K = 10 at fixed total and at fixed
                           per-district traffic
    T4_energy_measured     the lifecycle model re-run with the measured Pi parameters
                           (per-operation energy, idle draw, ARM/x86 slowdown) next to the
                           baseline assumptions; shared vs dedicated gateway scenarios
    T5_scenarios           observed-week vs annualised figures, the full-history and capped
                           scenarios reconciled, and the traffic multiple at which upkeep crosses
                           1 % and 10 % of idle
    T6_trigger_cost        bytes per gateway-year of the city-wide drift statistic exchange
    T7_wallclock_2018      wall-clock span of the 2018 windows and of eight consecutive windows
    T8_pairs               paired differences with 95 % CI for the recommendation pairs
"""
from __future__ import annotations
import os
import sys
import json
import glob
import argparse
import numpy as np
import pandas as pd
from scipy import stats

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sustain.lifecycle import ASSUMPTIONS, annualise, PROTO_LABEL, POLICY_LABEL  # noqa: E402

WINDOWS_PER_DAY = 8
N_FEATS = {"cic2017": 77, "cic2018": 76}


# ----------------------------------------------------------------------------------------------
# loading
# ----------------------------------------------------------------------------------------------
def load_replays(results_dir: str) -> tuple[pd.DataFrame, dict]:
    """One row per replay file; `extra` keeps the per-family and per-district dicts by index."""
    rows, extra = [], {}
    for f in sorted(glob.glob(os.path.join(results_dir, "*", "*", "replay_*.json"))):
        d = json.load(open(f))
        s, a = d["summary"], d["args"]
        k = int(s.get("k", 5))
        days = s["n_test_windows"] / WINDOWS_PER_DAY
        row = dict(dataset=a["dataset"], set=a["set"], config=a["config"], protocol=s["protocol"],
                   policy=s["policy"], seed=int(s["seed"]), k=k,
                   n_windows=s["n_windows"], n_test_windows=s["n_test_windows"],
                   mean_f1=s["mean_f1"], stream_f1=s["stream_f1"], stream_recall=s["stream_recall"],
                   stream_fpr=s["stream_fpr"], missed_attacks=s["missed_attacks"], false_alarms=s["false_alarms"],
                   false_alerts_per_gw_day=s["false_alarms"] / days / k,
                   n_retrain=s["n_retrain"], n_retrain_no_labels=s.get("n_retrain_no_labels", 0),
                   retrain_cpu_s=s["retrain_cpu_s"], infer_cpu_s=s["infer_cpu_s"],
                   trigger_cpu_s=s.get("trigger_cpu_s", 0.0), retrain_gflop=s["retrain_gflop"],
                   bytes_up=s["bytes_up"], bytes_down=s["bytes_down"], raw_bytes=s["raw_bytes"], tx=s["tx"],
                   macro_recall=s.get("macro_recall", np.nan), worst_district_f1=s.get("worst_district_f1", np.nan),
                   label_delay=s.get("label_delay", 0), label_mode=s.get("label_mode", "full"),
                   label_frac=s.get("label_frac", 1.0), file=f)
        i = len(rows)
        rows.append(row)
        extra[i] = dict(family=s.get("family"), district=s.get("district"),
                        per_window=d["per_window"], events=d["events"])
    df = pd.DataFrame(rows)
    return df, extra


def ci95(x: pd.Series) -> float:
    x = pd.Series(x).dropna()
    n = len(x)
    if n < 2:
        return 0.0
    return float(stats.t.ppf(0.975, n - 1) * x.std(ddof=1) / np.sqrt(n))


def mean_ci(df: pd.DataFrame, keys: list, cols: list) -> pd.DataFrame:
    g = df.groupby(keys)
    out = g[cols].mean()
    for c in cols:
        out[c + "_ci"] = g[c].apply(ci95)
    out["n_seeds"] = g.size()
    return out.reset_index()


# ----------------------------------------------------------------------------------------------
# T1 per-family recall
# ----------------------------------------------------------------------------------------------
def t1_family(df: pd.DataFrame, extra: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    fam_rows = []
    sub = df[df.set == "family"]
    for i, r in sub.iterrows():
        for name, v in (extra[i]["family"] or {}).items():
            fam_rows.append(dict(dataset=r.dataset, protocol=r.protocol, policy=r.policy, seed=r.seed,
                                 family=name, n=v["n"], tp=v["tp"], recall=v["recall"]))
    fam = pd.DataFrame(fam_rows)
    # support is the same for every protocol/policy/seed of a dataset (same stream); average over seeds
    per_family = fam.groupby(["dataset", "protocol", "policy", "family"]).agg(
        n=("n", "mean"), recall=("recall", "mean"), recall_ci=("recall", ci95)).reset_index()
    headline = mean_ci(sub, ["dataset", "protocol", "policy"],
                       ["mean_f1", "stream_f1", "stream_recall", "macro_recall", "worst_district_f1",
                        "false_alerts_per_gw_day", "stream_fpr", "n_retrain"])
    return per_family, headline


# ----------------------------------------------------------------------------------------------
# T2 label availability
# ----------------------------------------------------------------------------------------------
def t2_labels(df: pd.DataFrame) -> pd.DataFrame:
    base = df[(df.set == "family") & df.protocol.isin(["tree_cap", "fedavg"]) &
              df.policy.isin(["every_1", "every_8", "drift", "drift_fb"])].copy()
    base["config"] = "base"
    lab = pd.concat([base, df[df.set == "labels"]], ignore_index=True)
    order = {"base": 0, "delay1": 1, "delay2": 2, "delay8": 3, "rand50": 4, "alert": 5}
    out = mean_ci(lab, ["dataset", "protocol", "policy", "config"],
                  ["mean_f1", "stream_f1", "stream_recall", "stream_fpr", "macro_recall",
                   "n_retrain", "n_retrain_no_labels", "false_alerts_per_gw_day"])
    out["order"] = out.config.map(order)
    return out.sort_values(["dataset", "protocol", "policy", "order"]).drop(columns="order")


# ----------------------------------------------------------------------------------------------
# T3 partition
# ----------------------------------------------------------------------------------------------
def t3_partition(df: pd.DataFrame) -> pd.DataFrame:
    base = df[(df.set == "family") & df.protocol.isin(["tree_cap", "mlp_local", "fedavg", "lpra"]) &
              df.policy.isin(["every_1", "drift"])].copy()
    base["config"] = "dom70"
    part = pd.concat([base, df[df.set.isin(["partition", "clientfixed"])]], ignore_index=True)
    part["flows_per_district_day"] = np.where(part.config == "k10fixed", 32000,
                                              np.where(part.config == "k10", 16000, 32000))
    order = {"dom50": 0, "dom70": 1, "dom90": 2, "k10": 3, "k10fixed": 4}
    out = mean_ci(part, ["dataset", "protocol", "policy", "config", "k", "flows_per_district_day"],
                  ["mean_f1", "stream_f1", "worst_district_f1", "macro_recall", "n_retrain",
                   "retrain_cpu_s", "bytes_up", "bytes_down", "tx", "false_alerts_per_gw_day"])
    out["retrain_cpu_s_per_gw"] = out.retrain_cpu_s / out.k
    out["order"] = out.config.map(order)
    return out.sort_values(["dataset", "protocol", "policy", "order"]).drop(columns="order")


# ----------------------------------------------------------------------------------------------
# T4 energy with the measured parameters
# ----------------------------------------------------------------------------------------------
def pi_parameters(pi_json: str, x86_json: str) -> dict:
    pi = json.load(open(pi_json))
    x86 = json.load(open(x86_json))
    P = {}
    for w in ("tree_refit", "mlp_update", "inference"):
        m = pi["results"][w]["mean"]
        P[w] = dict(pi_cpu_s=m["op_cpu_s"], x86_cpu_s=x86["results"][w]["mean"]["op_cpu_s"],
                    slowdown=m["op_cpu_s"] / x86["results"][w]["mean"]["op_cpu_s"],
                    incremental_w=m["incremental_power_w"], active_w=m["mean_power_w"],
                    j_per_op=m["energy_per_op_wh"] * 3600,
                    j_per_op_ci=stats.t.ppf(0.975, 2) * m["sd"]["energy_per_op_wh"] * 3600 / np.sqrt(3))
    P["idle_w"] = pi["idle_power_w"]["mean"]
    P["idle_w_sd"] = pi["idle_power_w"]["sd"]
    P["board"] = pi["board"]
    return P


def measured_assumptions(P: dict, protocol: str, variant: str) -> dict:
    """ASSUMPTIONS with the Pi measurement substituted. variant: 'incremental' charges the power
    above idle (the detector shares a gateway that is on anyway); 'active' charges the whole draw
    while busy (as the baseline model does with P_edge_W = 3 W)."""
    A = dict(ASSUMPTIONS)
    w = "tree_refit" if protocol in ("tree_local", "tree_cap") else "mlp_update"
    A["edge_slowdown"] = P[w]["slowdown"]
    A["P_edge_W"] = P[w]["incremental_w"] if variant == "incremental" else P[w]["active_w"]
    A["gateway_idle_W"] = P["idle_w"]
    return A


OPS_PER_RETRAIN = dict(tree_local=("tree_refit", 1), tree_cap=("tree_refit", 1), mlp_local=("mlp_update", 1),
                       fedavg=("mlp_update", 5), lpra=("mlp_update", 5))   # 5 FedAvg rounds x 2 local epochs


def direct_energy(r: pd.Series, P: dict) -> dict:
    """Per-gateway-year energy from the measured joules per operation and the replay's event
    counts, without any CPU-second conversion. The tree figure is for a full 160,000-flow
    history (the cap), an upper bound while the history is still filling."""
    scale = ASSUMPTIONS["windows_per_year"] / r.n_test_windows
    retrains_year = r.n_retrain * scale
    if r.protocol == "central":
        j_train = 0.0
    else:
        w, n = OPS_PER_RETRAIN[r.protocol]
        j_train = retrains_year * n * P[w]["j_per_op"]
    # inference: measured on a 3,940-flow window; 32,000 flows per gateway-day x 365
    j_infer = P["inference"]["j_per_op"] / 3940 * 32000 * 365
    return dict(kwh_train_direct=j_train / 3.6e6, kwh_infer_direct=j_infer / 3.6e6)


def t4_energy(df: pd.DataFrame, P: dict) -> pd.DataFrame:
    sub = df[df.set == "family"]
    rows = []
    for _, r in sub.iterrows():
        k = int(r.k)
        for variant, A in (("baseline", ASSUMPTIONS),
                           ("measured_incremental", measured_assumptions(P, r.protocol, "incremental")),
                           ("measured_active", measured_assumptions(P, r.protocol, "active")),
                           ("measured_direct", measured_assumptions(P, r.protocol, "incremental"))):
            a = annualise(r, A, k)
            if variant == "measured_direct":
                d = direct_energy(r, P)
                a["kwh_train_edge"] = d["kwh_train_direct"]
                a["kwh_infer_edge"] = d["kwh_infer_direct"]
                a["kwh_per_gw_year"] = d["kwh_train_direct"] + d["kwh_infer_direct"] + a["kwh_network"] + a["kwh_train_cloud"] / k
                a["upkeep_share_of_idle"] = a["kwh_per_gw_year"] / a["kwh_gateway_idle_year"]
                a["kgco2e_per_gw_year"] = a["kwh_per_gw_year"] * A["kgCO2e_per_kWh"]
            a.update(dataset=r.dataset, variant=variant, edge_slowdown=A["edge_slowdown"],
                     P_edge_W=A["P_edge_W"], gateway_idle_W=A["gateway_idle_W"])
            # dedicated gateway: the whole idle draw is attributable to detection
            a["kwh_dedicated_gw_year"] = a["kwh_per_gw_year"] + A["gateway_idle_W"] * 24 * 365 / 1000
            rows.append(a)
    lt = pd.DataFrame(rows)
    cols = ["retrains_per_year", "train_cpu_h_per_gw_year", "kwh_train_edge", "kwh_infer_edge", "kwh_network",
            "kwh_per_gw_year", "upkeep_share_of_idle", "kgco2e_per_gw_year", "kwh_dedicated_gw_year",
            "gb_model_per_gw_year", "gb_raw_per_gw_year", "mean_f1", "stream_f1"]
    out = mean_ci(lt, ["dataset", "protocol", "policy", "variant", "edge_slowdown", "P_edge_W", "gateway_idle_W"], cols)
    out["upkeep_share_pct"] = 100 * out.upkeep_share_of_idle
    out["upkeep_share_pct_ci"] = 100 * out.upkeep_share_of_idle_ci
    return out


# ----------------------------------------------------------------------------------------------
# T5 scenarios: observed vs annualised, reconciliation, traffic multiple to cross 1 % / 10 %
# ----------------------------------------------------------------------------------------------
def t5_scenarios(df: pd.DataFrame, P: dict) -> pd.DataFrame:
    sub = df[(df.set == "family") & (df.policy == "every_1")]
    rows = []
    for (ds, proto), g in sub.groupby(["dataset", "protocol"]):
        for variant in ("baseline", "measured_incremental", "measured_active"):
            A = ASSUMPTIONS if variant == "baseline" else measured_assumptions(P, proto, variant.split("_")[1])
            k = int(g.k.iloc[0])
            ann = pd.DataFrame([annualise(r, A, k) for _, r in g.iterrows()])
            kwh_idle = A["gateway_idle_W"] * 24 * 365 / 1000
            # observed test period (n_test_windows / 8 days), per gateway, in Wh
            days = g.n_test_windows.iloc[0] / WINDOWS_PER_DAY
            obs_wh = ann.kwh_per_gw_year.mean() * 1000 * days / 365
            share = ann.upkeep_share_of_idle.mean()
            # the compute terms scale linearly with traffic (flows per window); network terms too.
            rows.append(dict(dataset=ds, protocol=proto, variant=variant, edge_slowdown=A["edge_slowdown"],
                             P_edge_W=A["P_edge_W"], gateway_idle_W=A["gateway_idle_W"],
                             observed_days=days, observed_wh_per_gw=obs_wh,
                             train_cpu_h_per_gw_year=ann.train_cpu_h_per_gw_year.mean(),
                             kwh_per_gw_year=ann.kwh_per_gw_year.mean(), kwh_idle_year=kwh_idle,
                             upkeep_share_pct=100 * share,
                             traffic_multiple_for_1pct=0.01 / share if share > 0 else np.inf,
                             traffic_multiple_for_10pct=0.10 / share if share > 0 else np.inf,
                             flows_per_gw_day_for_1pct=32000 * 0.01 / share if share > 0 else np.inf))
    return pd.DataFrame(rows)


def t5b_full_history(P: dict, x86_cpu_h: float = 144.0, x86_us_per_flow: float = 30.2) -> pd.DataFrame:
    """The baseline full-history scenario (144 x86 CPU-hours per gateway-year, 30.2 us per flow
    of history on x86) converted with the measured Pi figures, under each convention."""
    idle_meas = P["idle_w"] * 24 * 365 / 1000
    idle_sub = ASSUMPTIONS["gateway_idle_W"] * 24 * 365 / 1000
    tree = P["tree_refit"]
    pi_us_per_flow = tree["pi_cpu_s"] / 160000 * 1e6
    rows = []
    def add(name, pi_hours, watts, idle, note):
        kwh = pi_hours * watts / 1000
        rows.append(dict(convention=name, pi_hours=pi_hours, watts=watts, kwh_per_gw_year=kwh,
                         idle_kwh_year=idle, share_of_idle_pct=100 * kwh / idle, note=note))
    add("baseline (5x, 3 W, idle 2.7 W)", x86_cpu_h * 5, 3.0, idle_sub, "the baseline assumptions")
    add("measured slowdown, incremental power", x86_cpu_h * tree["slowdown"], tree["incremental_w"], idle_meas,
        "x86 CPU-hours x measured ARM/x86 ratio, power above idle")
    add("measured slowdown, active power", x86_cpu_h * tree["slowdown"], tree["active_w"], idle_meas,
        "x86 CPU-hours x measured ARM/x86 ratio, whole draw while busy")
    add("measured us/flow, incremental power", x86_cpu_h * pi_us_per_flow / x86_us_per_flow, tree["incremental_w"], idle_meas,
        f"Pi refit time per flow of history ({pi_us_per_flow:.1f} us) against the replay's fitted slope ({x86_us_per_flow} us)")
    add("measured us/flow, active power", x86_cpu_h * pi_us_per_flow / x86_us_per_flow, tree["active_w"], idle_meas,
        "same, whole draw while busy")
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
# T6 distributed trigger: cost of the city-wide drift statistic
# ----------------------------------------------------------------------------------------------
def t6_trigger_cost(df: pd.DataFrame) -> pd.DataFrame:
    """The drift statistic is computed on the pooled window. A distributed version exchanges, per
    window, each gateway's feature-mean vector (n_feats float32) and its flow count, and receives
    the decision with the pooled statistic back (the pooled mean needs the per-gateway means and
    counts only; no variance is required). Bytes per gateway-year for 8 windows/day."""
    rows = []
    for ds, nf in N_FEATS.items():
        for k in (5, 10):
            up = (nf + 1) * 4
            down = (nf + 1) * 4
            per_year = (up + down) * ASSUMPTIONS["windows_per_year"]
            rows.append(dict(dataset=ds, k=k, n_feats=nf, bytes_up_per_window=up, bytes_down_per_window=down,
                             mb_per_gw_year=per_year / 1e6,
                             mb_per_city_year=per_year * k / 1e6,
                             kwh_per_gw_year=per_year / 1e9 * ASSUMPTIONS["kWh_per_GB_network"]))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
# T7 2018 wall-clock
# ----------------------------------------------------------------------------------------------
def t7_wallclock(results_dir: str) -> pd.DataFrame:
    rows = []
    for f in sorted(glob.glob(os.path.join(results_dir, "cic2018", "window_times_s*.csv"))):
        w = pd.read_csv(f, parse_dates=["start", "end"])
        seed = int(f.split("_s")[-1].split(".")[0])
        good = w[(w.span_min > 0) & (w.span_min < 24 * 60)]            # drop windows with a corrupt timestamp
        bad = len(w) - len(good)
        day = good.groupby("day").agg(first=("start", "min"), last=("end", "max"), n=("window", "count"))
        day_span_h = (day["last"] - day["first"]).dt.total_seconds() / 3600
        rows.append(dict(seed=seed, n_windows=len(w), n_windows_bad_timestamp=bad,
                         window_span_min_median=good.span_min.median(),
                         window_span_min_p25=good.span_min.quantile(0.25),
                         window_span_min_p75=good.span_min.quantile(0.75),
                         window_span_min_min=good.span_min.min(), window_span_min_max=good.span_min.max(),
                         eight_window_span_h_median=day_span_h.median(),
                         eight_window_span_h_min=day_span_h.min(), eight_window_span_h_max=day_span_h.max(),
                         capture_days=len(day)))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
# T8 paired differences
# ----------------------------------------------------------------------------------------------
PAIRS = [  # (dataset, protocol, policy A, policy B, set/config)
    ("cic2017", "tree_cap", "drift", "every_1"), ("cic2017", "tree_cap", "drift_fb", "every_1"),
    ("cic2017", "fedavg", "drift", "every_1"), ("cic2017", "tree_cap", "every_8", "every_1"),
    ("cic2018", "tree_cap", "drift", "every_1"), ("cic2018", "tree_cap", "drift_fb", "every_1"),
    ("cic2018", "tree_cap", "drift_fb", "drift"), ("cic2018", "fedavg", "drift_fb", "every_1"),
    ("cic2018", "tree_cap", "every_8", "every_1"),
    # fallback against the trigger alone on the other stream and learners
    ("cic2017", "tree_cap", "drift_fb", "drift"), ("cic2017", "fedavg", "drift_fb", "drift"),
    ("cic2017", "central", "drift_fb", "drift"), ("cic2018", "fedavg", "drift_fb", "drift"),
]


def t8_pairs(df: pd.DataFrame, P: dict) -> pd.DataFrame:
    sub = df[df.set == "family"]
    rows = []
    for ds, proto, pa, pb in PAIRS:
        a = sub[(sub.dataset == ds) & (sub.protocol == proto) & (sub.policy == pa)].set_index("seed", drop=False)
        b = sub[(sub.dataset == ds) & (sub.protocol == proto) & (sub.policy == pb)].set_index("seed", drop=False)
        seeds = sorted(set(a.index) & set(b.index))
        if not seeds:
            continue
        A = measured_assumptions(P, proto, "incremental")
        ea = pd.Series({s: annualise(a.loc[s], A, int(a.loc[s].k))["kwh_per_gw_year"] for s in seeds})
        eb = pd.Series({s: annualise(b.loc[s], A, int(b.loc[s].k))["kwh_per_gw_year"] for s in seeds})
        d_f1 = a.loc[seeds, "stream_f1"] - b.loc[seeds, "stream_f1"]
        d_mf1 = a.loc[seeds, "mean_f1"] - b.loc[seeds, "mean_f1"]
        d_rt = a.loc[seeds, "n_retrain"] - b.loc[seeds, "n_retrain"]
        rows.append(dict(dataset=ds, protocol=proto, policy_a=pa, policy_b=pb, n_seeds=len(seeds),
                         d_stream_f1=d_f1.mean(), d_stream_f1_ci=ci95(d_f1),
                         d_mean_f1=d_mf1.mean(), d_mean_f1_ci=ci95(d_mf1),
                         d_retrains=d_rt.mean(), retrain_ratio=a.loc[seeds, "n_retrain"].sum() / max(b.loc[seeds, "n_retrain"].sum(), 1),
                         d_kwh_gw_year=(ea - eb).mean(), d_kwh_gw_year_ci=ci95(ea - eb),
                         kwh_ratio=ea.mean() / eb.mean() if eb.mean() > 0 else np.nan))
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=os.path.join(ROOT, "results_revision"))
    ap.add_argument("--pi", required=True, help="pi_bench.py output with the meter")
    ap.add_argument("--x86", required=True, help="pi_bench.py --no-meter output on the x86 host")
    ap.add_argument("--out", default=os.path.join(ROOT, "analysis_revision"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    df, extra = load_replays(a.results)
    df.drop(columns="file").to_csv(os.path.join(a.out, "T0_all_replays.csv"), index=False)
    print(f"{len(df)} replays: " + ", ".join(f"{ds} {n}" for ds, n in df.groupby("dataset").size().items()))
    P = pi_parameters(a.pi, a.x86)
    json.dump(P, open(os.path.join(a.out, "pi_parameters.json"), "w"), indent=1)

    per_family, headline = t1_family(df, extra)
    per_family.to_csv(os.path.join(a.out, "T1_family_recall.csv"), index=False)
    headline.to_csv(os.path.join(a.out, "T1_headline.csv"), index=False)
    t2_labels(df).to_csv(os.path.join(a.out, "T2_label_availability.csv"), index=False)
    t3_partition(df).to_csv(os.path.join(a.out, "T3_partition.csv"), index=False)
    t4_energy(df, P).to_csv(os.path.join(a.out, "T4_energy_measured.csv"), index=False)
    t5_scenarios(df, P).to_csv(os.path.join(a.out, "T5_scenarios.csv"), index=False)
    t5b_full_history(P).to_csv(os.path.join(a.out, "T5b_full_history.csv"), index=False)
    t6_trigger_cost(df).to_csv(os.path.join(a.out, "T6_trigger_cost.csv"), index=False)
    t7_wallclock(a.results).to_csv(os.path.join(a.out, "T7_wallclock_2018.csv"), index=False)
    t8_pairs(df, P).to_csv(os.path.join(a.out, "T8_pairs.csv"), index=False)
    print("written to", a.out)


if __name__ == "__main__":
    main()
