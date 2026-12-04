#!/usr/bin/env python3
"""
make_revision_supplementary.py -- the revision's supplementary worksheets (S6-S15 and an index),
from the tables of tools/analyse_revision.py and the replay files.

    python tools/make_revision_supplementary.py --tables analysis_revision --results results_revision \
        --pi pi_meter_run1.json --x86 results_revision/x86_bench.json --out Supplementary_Materials_v20.xlsx \
        [--base Supplementary_Materials_v19.xlsx]

With --base, the sheets of the submitted workbook (S1-S5) are copied first and the new sheets appended.
"""
from __future__ import annotations
import os
import sys
import json
import glob
import argparse
import numpy as np
import pandas as pd
from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
from sustain.lifecycle import ASSUMPTIONS, annualise  # noqa: E402
import analyse_revision as AR  # noqa: E402

FONT = "Arial"


def style(ws, header_rows=1, widths=None):
    for row in ws.iter_rows():
        for c in row:
            c.font = Font(name=FONT, size=9)
    for r in range(1, header_rows + 1):
        for c in ws[r]:
            c.font = Font(name=FONT, size=9, bold=True)
            c.fill = PatternFill("solid", fgColor="E7E6E6")
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, col in enumerate(ws.columns, start=1):
        w = widths.get(i) if widths else None
        if w is None:
            w = min(max(len(str(c.value)) if c.value is not None else 0 for c in col) + 2, 60)
        ws.column_dimensions[get_column_letter(i)].width = max(w, 8)
    ws.freeze_panes = ws.cell(row=header_rows + 1, column=1)


def df_to_sheet(wb, name, df, note=None):
    ws = wb.create_sheet(name[:31])
    r0 = 1
    if note:
        ws.cell(row=1, column=1, value=note).font = Font(name=FONT, size=9, italic=True)
        r0 = 3
    for j, col in enumerate(df.columns, start=1):
        ws.cell(row=r0, column=j, value=str(col))
    for i, row in enumerate(df.itertuples(index=False), start=r0 + 1):
        for j, v in enumerate(row, start=1):
            if isinstance(v, (np.floating, float)):
                v = None if (isinstance(v, float) and np.isnan(v)) else float(v)
            elif isinstance(v, (np.integer,)):
                v = int(v)
            ws.cell(row=i, column=j, value=v)
    style(ws, header_rows=r0)
    return ws


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tables", required=True); ap.add_argument("--results", required=True)
    ap.add_argument("--pi", required=True); ap.add_argument("--x86", required=True)
    ap.add_argument("--pi2", default=None, help="second Pi measurement (automatic meter readout with clock/throttle log)")
    ap.add_argument("--ambient-c", default=None, help="ambient temperature during the second measurement, degrees C")
    ap.add_argument("--out", required=True); ap.add_argument("--base", default=None)
    ap.add_argument("--reference", default=os.path.join(ROOT, "results_reference"), help="the submitted 2017 replays, for the reconciliation sheet")
    a = ap.parse_args()
    T = a.tables
    df, extra = AR.load_replays(a.results)
    P = AR.pi_parameters(a.pi, a.x86)

    wb = load_workbook(a.base) if a.base else Workbook()
    if not a.base:
        wb.remove(wb.active)

    # ---------------- Index --------------------------------------------------------------------
    idx = wb.create_sheet("Index", 0)
    rows = [
        ["Supplementary Materials, revision (v39). Every number of the main text that comes from the revision runs is listed below with the worksheet, protocol, policy, metric and column that hold it. Sheets S1-S5 are those of the submitted version (unchanged, in the submitted workbook); S6-S15 are new and in this workbook."],
        [],
        ["Definitions"],
        ["observed", "a quantity summed over the held-out windows of one replay (24 windows = 3 capture days on CIC-IDS2017; 64 windows = 8 capture days on CSE-CIC-IDS2018), with no scaling"],
        ["annualised", "the observed quantity x s, s = 2,920 / n held-out windows (eight windows per day x 365 days), and / K for per-gateway figures (Equation (1) of the main text)"],
        ["mean, ci", "mean over the five seeds (42-46) and the half-width of the 95 % t-interval (4 degrees of freedom); paired differences are computed per seed before averaging"],
        ["upkeep_share_pct", "kWh per gateway-year / (P_idle x 8,760 h / 1000); P_idle = 2.7 W (baseline) or 1.566 W (measured)"],
        ["codes", "protocols: tree_cap = Edge tree (1-day history), tree_local = Edge tree (full history), mlp_local = Edge MLP (continual), fedavg = FedAvg, lpra = LPRA, central = Centralised; policies: every_1 = every window, every_4 = every 4 windows, every_8 = daily, drift = drift trigger, drift_fb = drift trigger + daily fallback"],
        ["convention", "baseline: sigma = 5, P_edge = 3 W, idle 2.7 W; measured_incremental: sigma and power above idle per workload (S10), idle 1.566 W; measured_active: whole draw while busy; measured_direct: measured joules per operation x event counts"],
        [],
        ["Main-text number", "Section / Table / Figure", "Worksheet", "Protocol", "Policy / configuration", "Metric and column"],
        ["stream F1 0.856 (tree every window, 2017)", "Table 21, Section 4.9", "S11_observed_annualised", "tree_cap", "every_1", "stream_f1 (mean over seeds)"],
        ["macro recall 0.33 / stream recall 0.75", "Table 21, Section 4.9", "S11_observed_annualised", "tree_cap", "every_1", "macro_recall, stream_recall"],
        ["false alerts 58 per gateway-day", "Table 21", "S11_observed_annualised", "tree_cap", "every_1", "false_alerts_per_gw_day = false_alarms / (n_test_windows/8) / k"],
        ["Bot recall 0.07 (drift) vs 0.88 (every window), 2018", "Figure 10, Table S12", "S12_family_recall", "tree_cap", "drift / every_1", "recall for family 'bot', dataset cic2018"],
        ["delay 1 window: 0.589; delay 2: 0.345; delay 8: 0.135; 50 %: 0.836; benign-by-default: 0.006", "Table 22, Figure S2", "S8_label_availability", "tree_cap", "every_1 x config", "stream_f1 (mean), n_retrain, n_retrain_no_labels"],
        ["worst district 0.737 -> 0.494 (owner share 0.5 -> 0.9)", "Table S9, Figure S3", "S9_partition", "tree_cap", "every_1 x dom50/dom70/dom90", "worst_district_f1"],
        ["per-gateway CPU 61.2 -> 25.6 -> 49.5 CPU-s (K = 5, K = 10 fixed total, K = 10 fixed per-gateway)", "Section 4.11", "S9_partition", "tree_cap", "every_1 x dom70/k10/k10fixed", "retrain_cpu_s_per_gw"],
        ["idle 1.566 W; 10.8 J per refit; 0.116 J per MLP update; 10.5 mJ per window scored; sigma 3.75 / 6.5 / 7.4", "Section 3.10, Figure S1", "S10_pi_measurement", "-", "-", "blocks and per-operation means; x86 timing"],
        ["upkeep 0.08-0.17 % of idle (tree every window, measured)", "Table 23, Figure 11", "S13_energy_conventions", "tree_cap", "every_1", "upkeep_share_pct by convention (per seed and mean)"],
        ["raw export 1.6 % of measured idle", "Table 23, Section 4.12", "S13_energy_conventions", "central", "every_1", "upkeep_share_pct, measured_incremental"],
        ["full-history 144 CPU-h: 2.3-11.1 % of idle", "Section 4.12, Figure 11", "S13_full_history", "tree_local", "every_1 (scenario)", "share_of_idle_pct by convention"],
        ["traffic multiple to reach 1 % of idle", "Section 4.12", "S13_scenarios", "all", "every_1", "traffic_multiple_for_1pct"],
        ["window span 65 min; eight windows 12.0 h", "Section 4.13, Table S14", "S14_wallclock_2018", "-", "-", "span_min per window; per-seed summary at top"],
        ["observed Wh per gateway over the replay", "Section 4.13", "S13_scenarios", "all", "every_1", "observed_wh_per_gw"],
        ["drift vs every window: -0.004 +/- 0.005 (2017); -0.126 +/- 0.029 (2018); fallback +0.046 +/- 0.008", "Table 24, Section 4.14", "S15_pairs", "tree_cap", "pairs", "d_stream_f1, d_stream_f1_ci, retrain_ratio, kwh_ratio"],
        ["distributed trigger 1.8 MB per gateway-year", "Section 3.11", "S11_trigger_cost", "-", "-", "mb_per_gw_year"],
        ["worked reconciliation of Tables 12 and 13 (submitted 10 and 11) from replay totals", "Section 3.5, Table 6 and Table S11", "S11_reconciliation", "fedavg", "every_1, 2017", "formulas from the observed totals through Equation (1)"],
        ["second on-device measurement: automatic meter readout, per-second clock/voltage/throttle log", "Section 3.10", "S10_run2", "-", "-", "one row per block; clock_frac_nominal, throttled_union"],
        ["run 1 against run 2, energy and time per operation", "Section 3.10", "S10_run1_vs_run2", "-", "-", "J_rel_diff_pct"],
        ["notation of Equations (1)-(3) with the measured values", "Section 3.5, Table S6", "S6_notation", "-", "-", "symbol, unit, origin, meaning, measured value"],
        ["environment and parameters of every revision replay", "Section 3.7, Table S7", "S7_settings", "-", "-", "item, value"],
    ]
    for r in rows:
        idx.append(r)
    style(idx, header_rows=0, widths={1: 70, 2: 28, 3: 26, 4: 12, 5: 30, 6: 60})
    for c in idx[10]:
        c.font = Font(name=FONT, size=9, bold=True); c.fill = PatternFill("solid", fgColor="E7E6E6")

    # ---------------- S11: observed and annualised, per replay (family set) --------------------
    fam = df[df.set == "family"].copy()
    rows = []
    for _, r in fam.iterrows():
        k = int(r.k); s = ASSUMPTIONS["windows_per_year"] / r.n_test_windows
        ann = annualise(r, ASSUMPTIONS, k)
        rows.append(dict(dataset=r.dataset, protocol=r.protocol, policy=r.policy, seed=r.seed, n_test_windows=r.n_test_windows,
                         observed_days=r.n_test_windows / 8, s_annualisation=s, K=k,
                         stream_f1=r.stream_f1, mean_f1=r.mean_f1, stream_recall=r.stream_recall, stream_fpr=r.stream_fpr,
                         macro_recall=r.macro_recall, worst_district_f1=r.worst_district_f1,
                         false_alarms_observed=r.false_alarms, false_alerts_per_gw_day=r.false_alerts_per_gw_day,
                         n_retrain_observed=r.n_retrain, retrain_cpu_s_observed_city=r.retrain_cpu_s, infer_cpu_s_observed_city=r.infer_cpu_s,
                         bytes_up_observed_city=r.bytes_up, bytes_down_observed_city=r.bytes_down, raw_bytes_observed_city=r.raw_bytes, tx_observed_city=r.tx,
                         retrains_per_year=ann["retrains_per_year"], train_cpu_h_per_gw_year=ann["train_cpu_h_per_gw_year"],
                         gb_model_per_gw_year=ann["gb_model_per_gw_year"], gb_raw_per_gw_year=ann["gb_raw_per_gw_year"], tx_per_year=ann["tx_per_year"],
                         kwh_per_gw_year_baseline=ann["kwh_per_gw_year"], upkeep_share_pct_baseline=100 * ann["upkeep_share_of_idle"],
                         kgco2e_per_gw_year_baseline=ann["kgco2e_per_gw_year"]))
    df_to_sheet(wb, "S11_observed_annualised", pd.DataFrame(rows),
                "Observed = summed over the held-out windows of the replay (city totals unless named per gateway); annualised = x s / K (Equation (1)). One row per replay.")
    df_to_sheet(wb, "S11_trigger_cost", pd.read_csv(f"{T}/T6_trigger_cost.csv"), "Bytes of the distributed drift statistic (Algorithm 1): (n_feats + 1) float32 up per gateway and window and one decision down, 2,920 windows per year.")

    # ---------------- S11 reconciliation with formulas ---------------------------------------
    ws = wb.create_sheet("S11_reconciliation")
    r = fam[(fam.dataset == "cic2017") & (fam.protocol == "fedavg") & (fam.policy == "every_1")]
    if a.reference:   # the submitted replays: their CPU-seconds are the ones Tables 14-15 annualise
        ref = [json.load(open(f))["summary"] for f in sorted(glob.glob(os.path.join(a.reference, "replay_fedavg_every_1_s*.json")))]
        r = pd.DataFrame(ref)
        # CPU-seconds of the submitted tables come from the laptop run (results_sustain, Section 3.5 worked
        # example: 18.5 training and 0.3 inference CPU-s, city total); the reference folder holds the cloud
        # re-run, whose CPU-seconds are about 16 % lower while bytes and transactions are identical.
        r["retrain_cpu_s"] = 18.5; r["infer_cpu_s"] = 0.3
    inputs = [("retrain_cpu_s, city, observed (mean over seeds)", r.retrain_cpu_s.mean()),
              ("infer_cpu_s, city, observed", r.infer_cpu_s.mean()),
              ("bytes_up + bytes_down, city, observed (B)", (r.bytes_up + r.bytes_down).mean()),
              ("raw_bytes, city, observed (B)", r.raw_bytes.mean()),
              ("tx, city, observed", r.tx.mean()),
              ("n held-out windows", float(r.n_test_windows.iloc[0])),
              ("K", 5.0), ("windows per year", 2920.0), ("sigma (edge slowdown)", ASSUMPTIONS["edge_slowdown"]),
              ("P_edge (W)", ASSUMPTIONS["P_edge_W"]), ("I_net (kWh/GB)", ASSUMPTIONS["kWh_per_GB_network"]),
              ("bytes per tx", float(ASSUMPTIONS["bytes_per_tx"])), ("f_grid (kg CO2e/kWh)", ASSUMPTIONS["kgCO2e_per_kWh"]),
              ("P_idle (W)", ASSUMPTIONS["gateway_idle_W"])]
    ws.append(["Worked reconciliation: FedAvg re-trained every window, CIC-IDS2017, mean over seeds, through Equation (1). Inputs in blue are the observed totals of the submitted replays (results_sustain/replay_fedavg_every_1_s42-46.json on the laptop, as quoted in the worked example of Section 3.5: 18.5 training and 0.3 inference CPU-s; bytes and transactions are identical on every host, CPU-seconds are machine- and load-specific) and the assumptions of Table 6 (submitted Table 5); every other cell is a formula."])
    ws.append([])
    ws.append(["Input", "Value"])
    for name, v in inputs:
        ws.append([name, float(v)])
        ws.cell(row=ws.max_row, column=2).font = Font(name=FONT, size=9, color="0000FF")
    # rows: inputs occupy rows 4..17
    R = {name: 4 + i for i, (name, _) in enumerate(inputs)}
    ws.append([]); ws.append(["Derived", "Formula result", "Main-text figure it reproduces"])
    def add(name, formula, note=""):
        ws.append([name, formula, note])
    add("s = windows per year / n", f"=B{R['windows per year']}/B{R['n held-out windows']}", "121.67")
    srow = ws.max_row
    add("training CPU-s per city-year", f"=B{R['retrain_cpu_s, city, observed (mean over seeds)']}*B{srow}", "2,251 (Section 3.5 worked example)")
    add("training CPU-h per gateway-year", f"=B{ws.max_row}/B{R['K']}/3600", "0.125 (Table 12, col CPU-h)")
    add("model traffic GB per gateway-year", f"=B{R['bytes_up + bytes_down, city, observed (B)']}*B{srow}/B{R['K']}/1e9", "0.355 (Table 12)")
    gbmod = ws.max_row
    add("ledger GB per city-year", f"=B{R['tx, city, observed']}*B{R['bytes per tx']}*B{srow}/1e9", "0.532")
    gbled = ws.max_row
    add("kWh training + inference on the edge board per gateway-year", f"=(B{R['retrain_cpu_s, city, observed (mean over seeds)']}+B{R['infer_cpu_s, city, observed']})*B{srow}/B{R['K']}*B{R['sigma (edge slowdown)']}*B{R['P_edge (W)']}/3.6e6", "0.0019")
    kwhc = ws.max_row
    add("kWh network per gateway-year", f"=(B{gbmod}+B{gbled}/B{R['K']})*B{R['I_net (kWh/GB)']}", "0.0277")
    kwhn = ws.max_row
    add("kWh per gateway-year (E_gw)", f"=B{kwhc}+B{kwhn}", "0.0296 (Table 13)")
    egw = ws.max_row
    add("kg CO2e per gateway-year", f"=B{egw}*B{R['f_grid (kg CO2e/kWh)']}", "0.0129")
    add("idle kWh per gateway-year", f"=B{R['P_idle (W)']}*8760/1000", "23.65")
    add("upkeep share of idle (%)", f"=100*B{egw}/B{ws.max_row}", "0.13 %")
    add("kWh per city-year (E_city)", f"=B{egw}*B{R['K']}", "0.148")
    style(ws, header_rows=0, widths={1: 58, 2: 18, 3: 40})

    # ---------------- S8, S9 ------------------------------------------------------------------
    lab = df[df.set == "labels"].copy()
    base = df[(df.set == "family") & df.protocol.isin(["tree_cap", "fedavg"]) & df.policy.isin(["every_1", "every_8", "drift", "drift_fb"])].copy()
    base["config"] = "base"
    cols = ["dataset", "protocol", "policy", "config", "seed", "label_delay", "label_mode", "label_frac", "stream_f1", "mean_f1", "stream_recall", "stream_fpr",
            "macro_recall", "worst_district_f1", "false_alerts_per_gw_day", "n_retrain", "n_retrain_no_labels", "retrain_cpu_s", "bytes_up", "bytes_down", "tx"]
    df_to_sheet(wb, "S8_label_availability", pd.concat([base, lab])[cols].sort_values(["dataset", "protocol", "policy", "config", "seed"]),
                "Per-seed rows; config base = immediate complete labels (the submitted replay), delay1/2/8 = labels d windows late, rand50 = half the flows labelled, alert = benign-by-default. Means and intervals: Table 22 of the main text / T2 of the analysis.")
    df_to_sheet(wb, "S8_label_mean_ci", pd.read_csv(f"{T}/T2_label_availability.csv"))
    part = df[df.set.isin(["partition", "clientfixed"])].copy()
    base = df[(df.set == "family") & df.protocol.isin(["tree_cap", "mlp_local", "fedavg", "lpra"]) & df.policy.isin(["every_1", "drift"])].copy()
    base["config"] = "dom70"
    cols = ["dataset", "set", "protocol", "policy", "config", "k", "seed", "stream_f1", "mean_f1", "worst_district_f1", "macro_recall", "false_alerts_per_gw_day",
            "n_retrain", "retrain_cpu_s", "bytes_up", "bytes_down", "tx"]
    df_to_sheet(wb, "S9_partition", pd.concat([base, part])[cols].sort_values(["dataset", "protocol", "policy", "config", "seed"]),
                "Per-seed rows; dom50/dom70/dom90 = owner share 0.5/0.7/0.9 at K = 5; k10 = K = 10 at fixed total traffic (16,000 flows per gateway-day); k10fixed = K = 10 at 32,000 flows per gateway-day.")
    df_to_sheet(wb, "S9_partition_mean_ci", pd.read_csv(f"{T}/T3_partition.csv"))

    # ---------------- S13 energy per seed under the conventions ------------------------------
    rows = []
    for _, r in fam.iterrows():
        k = int(r.k)
        for variant, A in (("baseline", ASSUMPTIONS), ("measured_incremental", AR.measured_assumptions(P, r.protocol, "incremental")),
                           ("measured_active", AR.measured_assumptions(P, r.protocol, "active")), ("measured_direct", AR.measured_assumptions(P, r.protocol, "incremental"))):
            a_ = annualise(r, A, k)
            if variant == "measured_direct":
                d = AR.direct_energy(r, P)
                a_["kwh_train_edge"] = d["kwh_train_direct"]; a_["kwh_infer_edge"] = d["kwh_infer_direct"]
                a_["kwh_per_gw_year"] = d["kwh_train_direct"] + d["kwh_infer_direct"] + a_["kwh_network"] + a_["kwh_train_cloud"] / k
                a_["upkeep_share_of_idle"] = a_["kwh_per_gw_year"] / a_["kwh_gateway_idle_year"]
            rows.append(dict(dataset=r.dataset, protocol=r.protocol, policy=r.policy, seed=r.seed, convention=variant,
                             edge_slowdown=A["edge_slowdown"], P_edge_W=A["P_edge_W"], P_idle_W=A["gateway_idle_W"],
                             kwh_train_edge=a_["kwh_train_edge"], kwh_infer_edge=a_["kwh_infer_edge"], kwh_network=a_["kwh_network"],
                             kwh_train_cloud_share=a_["kwh_train_cloud"] / k, kwh_per_gw_year=a_["kwh_per_gw_year"],
                             upkeep_share_pct=100 * a_["upkeep_share_of_idle"], kwh_dedicated_gw_year=a_["kwh_per_gw_year"] + A["gateway_idle_W"] * 8.76))
    df_to_sheet(wb, "S13_energy_conventions", pd.DataFrame(rows), "Per seed and convention; Table 23 of the main text reports the means. Conventions defined on the Index sheet.")
    df_to_sheet(wb, "S13_energy_mean_ci", pd.read_csv(f"{T}/T4_energy_measured.csv"))
    df_to_sheet(wb, "S13_scenarios", pd.read_csv(f"{T}/T5_scenarios.csv"), "Observed Wh per gateway over the replay, annual kWh, share of idle and the traffic multiple at which the share reaches 1 % and 10 % (every-window re-training).")
    df_to_sheet(wb, "S13_full_history", pd.read_csv(f"{T}/T5b_full_history.csv"), "The uncapped full-history scenario (144 x86 CPU-hours per gateway-year) under each convention.")

    # ---------------- S10 Pi measurement ----------------------------------------------------
    pi = json.load(open(a.pi)); x86 = json.load(open(a.x86))
    blocks = pd.DataFrame(pi["blocks"])
    blocks.insert(0, "repetition", (blocks.index // 6) + 1)
    df_to_sheet(wb, "S10_pi_measurement", blocks, f"Raspberry Pi 4 Model B Rev 1.5 (4 GB), FNIRSI FNB58 inline meter; board: {pi['board']}; started {pi['started']}, finished {pi['finished']}. Energy readings are the meter's cumulative Wh typed at the start and end of each block.")
    res = []
    for w, v in pi["results"].items():
        m = v["mean"]; sd = m["sd"]
        res.append(dict(workload=w, pi_cpu_s_per_op=m["op_cpu_s"], pi_wall_s_per_op=m["op_wall_s"], x86_cpu_s_per_op=x86["results"][w]["mean"]["op_cpu_s"],
                        slowdown=m["op_cpu_s"] / x86["results"][w]["mean"]["op_cpu_s"], mean_power_w=m["mean_power_w"], idle_power_w=m["idle_power_w"],
                        incremental_power_w=m["incremental_power_w"], energy_per_op_wh=m["energy_per_op_wh"], energy_per_op_J=m["energy_per_op_wh"] * 3600,
                        sd_energy_per_op_J=sd["energy_per_op_wh"] * 3600, n_blocks=3))
    res.append(dict(workload="idle", mean_power_w=pi["idle_power_w"]["mean"], sd_energy_per_op_J=None, n_blocks=pi["idle_power_w"]["n"], incremental_power_w=0.0))
    df_to_sheet(wb, "S10_pi_per_operation", pd.DataFrame(res), f"Per-operation means over the three repetitions; x86 host: {x86['board'].get('platform','')}. Run 1: the throttled field of every block shows 0x50000, the two sticky 'has occurred since boot' bits (under-voltage and throttling occurred at some point in that boot session, which began with a display and keyboard attached); the active bits (0x1-0xF) were clear whenever read, but the clock was not logged during the workload blocks, which is why run 2 (sheet S10_run2) repeated the measurement with a per-second clock, voltage and throttle log.")

    if a.pi2:
        pi2 = json.load(open(a.pi2))
        b2 = pd.DataFrame([dict(repetition=i // 6 + 1, name=b["name"], n_ops=b["n_ops"], cpu_s=b["cpu_s"], wall_s=b["wall_s"],
                                mean_power_w=b.get("mean_power_w"), energy_wh=b.get("energy_wh"), meter_samples=b.get("meter", {}).get("samples"),
                                meter_coverage=b.get("meter", {}).get("coverage"), v_mean=b.get("meter", {}).get("v_mean"),
                                temp_start=b.get("temp_start"), temp_end=b.get("temp_end"),
                                clock_min_mhz=b.get("monitor", {}).get("min_arm_mhz"), clock_frac_nominal=b.get("monitor", {}).get("frac_at_nominal_clock"),
                                core_volt_min=b.get("monitor", {}).get("min_core_volt"), throttled_union=b.get("monitor", {}).get("throttled_union"))
                           for i, b in enumerate(pi2["blocks"])])
        ms = pi2.get("monitor_summary", {})
        df_to_sheet(wb, "S10_run2", b2, f"Second measurement, {pi2['started']} to {pi2['finished']}: the same 19 blocks, the meter read automatically over its data port "
                    f"(100 samples/s; {pi2['meter'].get('reports')} reports, energy = mean power x block duration) and the ARM clock, core voltage, throttle flags and "
                    f"temperature logged once per second. Nominal clock {pi2['board'].get('nominal_arm_mhz'):g} MHz (source: {pi2['board'].get('clock_source')}); "
                    f"minimum clock in the workload blocks {ms.get('min_arm_mhz', 0):.0f} MHz, at nominal in {100 * ms.get('frac_at_nominal_clock_min', 0):.0f} % of the samples of every block; "
                    f"throttle flags seen {ms.get('throttled_union')} (active throttling: {'yes' if ms.get('active_throttle_seen') else 'no'}); after the run {ms.get('throttled_after_run')}. "
                    f"Idle {pi2['idle_power_w']['mean']:.3f} W (sd {pi2['idle_power_w']['sd']:.3f}): higher than run 1 by the draw of the meter's electronics, fed from the board's USB port through the data cable, "
                    f"a constant removed by the idle subtraction. Ambient temperature {a.ambient_c or 'not recorded'} C (run 1: not recorded). Per-second logs: pi_meter_run2_monitor.csv and pi_meter_run2_meter.csv in the released results.")
        cmp = []
        for w in ("tree_refit", "mlp_update", "inference"):
            m1 = pi["results"][w]["mean"]; m2 = pi2["results"][w]["mean"]
            cmp.append(dict(workload=w, run1_wall_s=m1["op_wall_s"], run2_wall_s=m2["op_wall_s"], run1_J=m1["energy_per_op_wh"] * 3600, run2_J=m2["energy_per_op_wh"] * 3600,
                            J_rel_diff_pct=100 * (m2["energy_per_op_wh"] / m1["energy_per_op_wh"] - 1), run1_incremental_W=m1["incremental_power_w"], run2_incremental_W=m2["incremental_power_w"]))
        cmp.append(dict(workload="idle", run1_J=None, run2_J=None, run1_incremental_W=pi["idle_power_w"]["mean"], run2_incremental_W=pi2["idle_power_w"]["mean"]))
        df_to_sheet(wb, "S10_run1_vs_run2", pd.DataFrame(cmp), "Energy and time per operation of the two measurements; the main text uses run 1. The idle row gives the idle power of each run (W).")

    # ---------------- S12 family recall, S14 wall-clock, S15 pairs --------------------------
    df_to_sheet(wb, "S12_family_recall", pd.read_csv(f"{T}/T1_family_recall.csv"), "Per-family support (mean flows over seeds) and recall (mean and 95 % CI over seeds) for every headline protocol and policy.")
    df_to_sheet(wb, "S12_headline_mean_ci", pd.read_csv(f"{T}/T1_headline.csv"))
    wt = []
    for f in sorted(glob.glob(os.path.join(a.results, "cic2018", "window_times_s*.csv"))):
        w = pd.read_csv(f); w.insert(0, "seed", int(f.split("_s")[-1].split(".")[0])); wt.append(w)
    df_to_sheet(wb, "S14_wallclock_2018", pd.concat(wt), "Wall-clock start, end and span of every CSE-CIC-IDS2018 flow-count window per seed (from the release's Timestamp column); windows with span_min > 1,440 start with a corrupt timestamp in the source file.")
    df_to_sheet(wb, "S14_wallclock_summary", pd.read_csv(f"{T}/T7_wallclock_2018.csv"))
    df_to_sheet(wb, "S15_pairs", pd.read_csv(f"{T}/T8_pairs.csv"), "Paired differences over seeds (policy A minus policy B) with 95 % t-intervals; energy under the measured incremental convention.")


    # ---------------- S6 notation, S7 settings --------------------------------------------
    PI = json.load(open(f"{T}/pi_parameters.json"))
    t_, m_, i_ = PI["tree_refit"], PI["mlp_update"], PI["inference"]
    notation = [
        ("E_gw", "kWh per gateway-year", "Equation (1)", "annualised detection upkeep charged to one gateway (compute + network + ledger)", "-"),
        ("E_city", "kWh per city-year", "Equation (2)", "K x E_gw", "-"),
        ("C_gw, C_city", "kg CO2e per year", "Equation (3)", "f_grid x E_gw, f_grid x E_city", "-"),
        ("s = 2,920/n", "-", "assumed", "annualisation multiplier: eight windows per day x 365 days over the n held-out windows (n = 24 on CIC-IDS2017, 64 on CSE-CIC-IDS2018)", "-"),
        ("K", "districts", "design", "number of districts/gateways (5; 10 in Section 3.9)", "-"),
        ("tau_gw", "x86 CPU-s, city total", "measured in replay", "CPU-seconds spent on the gateways: re-training of the edge and federated protocols, inference of every protocol, the detector's own computation", "-"),
        ("tau_cloud", "x86 CPU-s, city total", "measured in replay", "CPU-seconds spent on the cloud host: re-training of the centralised protocol (zero for the others)", "-"),
        ("sigma", "-", "assumed 5 / measured (Section 3.10)", "slowdown of the gateway relative to the x86 replay host, per workload",
         f"tree {t_['slowdown']:.2f}, MLP {m_['slowdown']:.1f}, inference {i_['slowdown']:.1f}"),
        ("P_edge", "W", "assumed 3 / measured (Section 3.10)", "power charged while the gateway computes: whole draw while busy, or the increment above idle (Section 4.12 reports both)",
         f"tree +{t_['incremental_w']:.2f} ({t_['active_w']:.2f} whole), MLP +{m_['incremental_w']:.2f} ({m_['active_w']:.2f} whole), inference +{i_['incremental_w']:.2f}"),
        ("P_x86", "W", "assumed (Table 6)", "one-core power of the cloud host, no slowdown", "-"),
        ("P_idle", "W", "assumed 2.7 / measured (Section 3.10)", "standing draw of the gateway; the idle baseline is P_idle x 8,760 h per gateway-year", f"{PI['idle_w']:.3f} (SD {PI['idle_w_sd']:.3f})"),
        ("I_net", "kWh per GB", "assumed (Table 6)", "network electricity intensity", "-"),
        ("B_mod, B_raw, B_led", "bytes, city total", "measured in replay", "bytes of model traffic, exported flow records and ledger records (transactions x 6,076 B)", "-"),
        ("f_grid", "kg CO2e per kWh", "assumed (Table 6)", "grid emission factor", "-"),
        ("J_op (Section 4.12, direct convention)", "J per operation", "measured (Section 3.10)", "energy of one tree refit / one MLP update / one window scored, idle subtracted; multiplied by the replay's event counts instead of converting CPU-seconds",
         f"{t_['j_per_op']:.1f} / {m_['j_per_op']:.3f} / {i_['j_per_op']*1000:.1f} mJ"),
        ("d", "windows", "design (Section 3.8)", "label delay: labels of window w usable after window w + d (0, 1, 2, 8)", "-"),
        ("rho", "-", "design (Section 3.8)", "labelled fraction of flows (1.0; 0.5)", "-"),
        ("alpha", "-", "design (Section 3.9)", "owner share: fraction of an attack family placed in its home district (0.7; 0.5, 0.9)", "-"),
    ]
    df_to_sheet(wb, "S6_notation", pd.DataFrame(notation, columns=["Symbol", "Unit", "Origin", "Meaning", "Measured value (Section 3.10)"]),
                "Supplementary Table S6. Notation of Equations (1)-(3) of the main text (Section 3.5), with the origin of each quantity and the value measured in Section 3.10 where one exists.")
    settings = [
        ("Replay host", "Intel Core i5-11300H (4 cores, 3.10 GHz base), 8 GB of RAM visible to the virtual machine, Ubuntu 24.04 on WSL2 (Linux 6.6), Python 3.12.3, NumPy 2.5.4, pandas 3.1.0, scikit-learn 1.9.1, BLAS pinned to one thread"),
        ("Gateway (measurement)", "Raspberry Pi 4 Model B 4 GB Rev 1.5, Raspberry Pi OS (Debian 12), Python 3.11.2, scikit-learn 1.9.1; FNIRSI FNB58 USB meter, 0.1 mWh resolution"),
        ("Streams", "CIC-IDS2017 (40 windows, 24 held out); CSE-CIC-IDS2018 (80 windows, 64 held out); window = 20,000 flows; initial period = first 16 windows"),
        ("Districts", "K = 5, owner share 0.7 (main grid); owner share 0.5 and 0.9; K = 10 with fixed total (16,000 flows per gateway-day) and fixed per-gateway (32,000) traffic"),
        ("Learners", "capped edge tree (depth 8, history cap 160,000 flows); continual edge MLP (two-epoch partial fit); FedAvg (R = 5 rounds per re-training event, each 2 local epochs over the new flows, weighted averaging); LPRA; centralised learner (raw export)"),
        ("MLP architecture and optimiser", "two hidden layers (32, 16), ReLU, Adam, learning rate 1e-3, scikit-learn MLPClassifier defaults otherwise (batch 200, beta1 0.9, beta2 0.999); two epochs per update via partial_fit"),
        ("How the values were set", "window size, initial period, tree depth, MLP architecture/optimiser and the five FedAvg rounds inherited from the earlier study the replay extends (comparability); history cap sized to one city-day (fits gateway memory); fallback period a scenario, not a tuned default; drift and alert-rate thresholds fixed on the initial windows before any held-out window was replayed; standard detectors at library defaults; nothing selected on held-out detection"),
        ("Policies", "every window; every 4 windows; every 8 windows (daily); drift trigger; drift trigger with eight-window clock fallback (one capture day on 2017, about 12 h on 2018)"),
        ("Drift trigger", "standardised-mean distance of the pooled window to the initial-period reference; threshold calibrated on the initial windows; distributed form in Algorithm 1 (Table 7)"),
        ("Label availability", "delay 0, 1, 2, 8 windows; labelled fraction 0.5; benign-by-default (alert-confirmed labels); capped tree and FedAvg; four policies"),
        ("Seeds", "42-46 (five) for every setting; paired per-seed differences in Table 24"),
        ("Energy conventions", "baseline (sigma = 5, 3 W, idle 2.7 W); measured incremental; measured whole draw; measured direct (J per operation x events)"),
        ("Network and ledger intensities", "as Table 6 of the main text (unchanged)"),
        ("Drift trigger threshold", "theta = mean + 3 SD of the initial windows' distances between the window's standardised feature mean and the initial-period reference mu_0; fixed once on the initial period (only the ADWIN, KSWIN and DDM detectors are reset after a re-training)"),
        ("Standard drift detectors (main grid only)", "ADWIN and KSWIN on the mean absolute standardised feature value averaged over mini-batches of 100 flows (200 points per window), label-free; DDM on the 0/1 error of the deployed detector; each reset after a re-training; parameters as the river defaults (ADWIN delta = 0.002; KSWIN alpha = 0.005, window 100, statistic window 30; DDM warm-up 30, warning 2 s, drift 3 s; sustain/drift.py)"),
        ("Replays in the revision", "1,130 (565 per stream); 0 failed; per-replay JSON and window timing CSVs released with the code"),
        ("Metrics", "stream F1 (pooled), worst-district F1, per-family recall, false alerts per gateway-day, re-trainings decided and performed, CPU-s, bytes, ledger records, kWh per gateway-year, share of idle"),
    ]
    df_to_sheet(wb, "S7_settings", pd.DataFrame(settings, columns=["Item", "Value"]),
                "Supplementary Table S7. Environment and parameter values of every replay of the revision (Section 3.7).")
    import re as _re
    def _key(ws):
        m = _re.match(r"S(\d+)", ws.title)
        return (0, 0) if ws.title == "Index" else (1, int(m.group(1)) if m else 99)
    wb._sheets.sort(key=_key)
    wb.save(a.out)
    print("wrote", a.out, [ws.title for ws in wb.worksheets])


if __name__ == "__main__":
    main()
