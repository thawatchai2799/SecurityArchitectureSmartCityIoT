#!/usr/bin/env python3
"""
window_times_2018.py -- wall-clock span of every flow-count window of the CSE-CIC-IDS2018 stream.

The replays cut each capture day into eight windows of equal flow count. This tool rebuilds the
same windows (same sampling, same seed) and reports, for every window, the first and last flow
timestamp, so that the "daily" policy (every eight windows) can be compared with wall-clock time.

    python tools/window_times_2018.py --cicids-dir /path/to/cic2018/csv --seeds 42 43 44 45 46

Writes results_revision/cic2018/window_times_s<seed>.csv and a summary to the console.
"""
import os
import sys
import argparse
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import sustain.windows as W

_captured = {}


def _finish_with_times(d, day_order, windows_per_day, seed, k, sample_per_day, dataset, verbose):
    out = _orig_finish(d, day_order, windows_per_day, seed, k, sample_per_day, dataset, verbose)
    lab = "Label" if "Label" in d.columns else "label"
    kept = d.loc[d[lab].astype(str).str.strip().str.lower() != "label"].reset_index(drop=True)
    ts = W._parse_timestamps(kept["Timestamp"])
    if len(ts) != len(out["win"]):
        raise RuntimeError("row count mismatch while attaching timestamps")
    rows = []
    for w in range(out["meta"]["n_windows"]):
        m = out["win"] == w
        t = ts[m]
        rows.append(dict(window=w, day=str(out["day"][m][0]), flows=int(m.sum()),
                         start=t.min(), end=t.max(),
                         span_min=(t.max() - t.min()).total_seconds() / 60.0,
                         attack_share=float(out["y"][m].mean())))
    _captured[seed] = pd.DataFrame(rows)
    return out


_orig_finish = W._finish
W._finish = _finish_with_times


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cicids-dir", required=True)
    ap.add_argument("--seeds", type=int, nargs="*", default=[42, 43, 44, 45, 46])
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "results_revision", "cic2018"))
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    W.load_windows_2018(a.cicids_dir, sample_per_day=160000, windows_per_day=8, seeds=a.seeds, verbose=True)
    for sd in a.seeds:
        df = _captured[sd]
        p = os.path.join(a.out_dir, f"window_times_s{sd}.csv")
        df.to_csv(p, index=False)
        day = df.groupby("day").agg(start=("start", "min"), end=("end", "max"))
        day["hours"] = (day["end"] - day["start"]).dt.total_seconds() / 3600.0
        print(f"seed {sd}: window span median {df.span_min.median():.1f} min "
              f"(min {df.span_min.min():.1f}, max {df.span_min.max():.1f}); "
              f"capture day median {day.hours.median():.1f} h; written {p}")


if __name__ == "__main__":
    main()
