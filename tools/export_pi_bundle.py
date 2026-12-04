#!/usr/bin/env python3
"""
export_pi_bundle.py -- the data the on-device benchmark needs, cut from a window cache of the
submitted run, so that the gateway board does not have to read the raw CSV files.

    python tools/export_pi_bundle.py            # -> pi_bundle_cic2017_s42.npz (about 20-30 MB)

The bundle holds one district's traffic, standardised with the statistics of the initial training
period exactly as in the replay:
    X_hist, y_hist  the district's last 160,000 flows of the week: a full-cap history refit
                    (the tree_cap protocol once the cap binds)
    X_new,  y_new   the district's flows of one held-out window: one local update of the
                    continual MLP or of a FedAvg client, and one window of inference
    X_init, y_init  the district's flows of the initial training period (to warm-start the MLP
                    before timing starts)
"""
import os
import sys
import json
import argparse
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(ROOT, "results_sustain", "windows_s42_160000x8.npz"))
    ap.add_argument("--district", type=int, default=None,
                    help="district to export (default: the one with the most flows, so that the history cap binds)")
    ap.add_argument("--window", type=int, default=20, help="held-out window used for update/inference")
    ap.add_argument("--w-init", type=int, default=16)
    ap.add_argument("--cap", type=int, default=160000)
    ap.add_argument("--out", default=os.path.join(ROOT, "pi_bundle_cic2017_s42.npz"))
    a = ap.parse_args()
    z = np.load(a.cache, allow_pickle=True)
    X, y, win, dist = z["X"], z["y"], z["win"], z["district"]
    from sklearn.preprocessing import StandardScaler
    init = win < a.w_init
    scaler = StandardScaler().fit(X[init])               # exactly the replay's standardiser
    mu, sd = scaler.mean_.astype(np.float32), scaler.scale_.astype(np.float32)
    std = lambda A: ((A - mu) / sd).astype(np.float32)
    if a.district is None:
        a.district = int(np.argmax(np.bincount(dist)))
    dm = dist == a.district
    hist = np.where(dm)[0][-a.cap:]
    if len(hist) < a.cap:
        print(f"note: district {a.district} holds only {len(hist):,} flows this week, below the cap of {a.cap:,}; "
              f"the refit workload is its whole history")
    new = np.where(dm & (win == a.window))[0]
    ini = np.where(dm & init)[0]
    meta = dict(cache=os.path.basename(a.cache), district=a.district, window=a.window, cap=a.cap,
                n_hist=int(len(hist)), n_new=int(len(new)), n_init=int(len(ini)), n_feats=int(X.shape[1]),
                attack_share_hist=float(y[hist].mean()), attack_share_new=float(y[new].mean()))
    np.savez_compressed(a.out, X_hist=std(X[hist]), y_hist=y[hist], X_new=std(X[new]), y_new=y[new],
                        X_init=std(X[ini]), y_init=y[ini], meta=json.dumps(meta))
    print(f"written {a.out} ({os.path.getsize(a.out) / 1e6:.1f} MB): {meta}")


if __name__ == "__main__":
    main()
