#!/usr/bin/env python3
"""
run_revision.py -- the additional replays requested in the first review round.

    python run_revision.py --dataset cic2017
    python run_revision.py --dataset cic2018

Experiment sets (all with per-family and per-district accounting):
    family      the headline protocols and policies again, fully and immediately labelled
                (the baseline of the other sets, now with per-family recall and per-district
                confusion counts; detection results must equal the submitted replays)
    labels      delayed and incomplete labels: label delay of 1, 2 and 8 windows, 50 % of the
                flows labelled at random, and benign-by-default labelling (only alerted flows are
                checked by an analyst, every unflagged flow is labelled benign)
    partition   district heterogeneity and number of districts at fixed total traffic:
                owner share 0.5 and 0.9 (0.7 in the submitted study) at K = 5, and K = 10 at 0.7
    clientfixed K = 10 at fixed traffic per district (twice the flows of the K = 5 stream);
                needs the raw CSV files and about twice the memory per worker

Window caches are reused from the submitted run (results_sustain / results_sustain_cic2018);
only `clientfixed` builds new ones. Results go to results_revision/<dataset>/<set>/.
The run is resumable: a replay whose result file exists is skipped.

Options
    --sets family labels partition clientfixed   (default: all four, in this order)
    --workers N        parallel replays (default 3). Memory per worker is about 1 GB (2017), 1.7 GB
                       (2018, and 2017 clientfixed) and 3 GB (2018 clientfixed): run the 2018
                       clientfixed set with --workers 2, and check `free -g` inside WSL first.
    --seeds ...        default 42 43 44 45 46
    --cache-dir DIR    folder holding the window caches of the submitted run
    --cicids-dir DIR   raw CSV folder (only for clientfixed; searched under data/ if omitted)
    --quick            smoke test: one seed, FedAvg only, a few policies (10-20 min on the 2017
                       stream, longer on 2018; it uses the full window caches)
"""
import os
import sys
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"
import json
import glob
import time
import argparse
import multiprocessing as mp
import warnings
warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from run_everything import (hms, clock, Log, machine_info, cache_path, load_cache, _save_cache,
                            REF_SECONDS)

# ------------------------------------------------------------------------------------------------ #
#  the experiment design
# ------------------------------------------------------------------------------------------------ #
LABEL_CONFIGS = {                     # name -> replay keyword arguments
    "delay1": dict(label_delay=1),
    "delay2": dict(label_delay=2),
    "delay8": dict(label_delay=8),
    "rand50": dict(label_mode="random", label_frac=0.5),
    "alert":  dict(label_mode="alert"),
}
PART_CONFIGS = {                      # name -> (K, owner share, flows per capture day)
    "dom50": (5, 0.5, 160000),
    "dom90": (5, 0.9, 160000),
    "k10":   (10, 0.7, 160000),
}
CLIENT_CONFIGS = {"k10fixed": (10, 0.7, 320000)}

SETS = {
    "family": dict(protocols=["tree_cap", "mlp_local", "fedavg", "lpra", "central"],
                   policies=["static", "every_1", "every_8", "drift", "drift_fb"],
                   configs={"base": {}}),
    "labels": dict(protocols=["tree_cap", "fedavg"],
                   policies=["every_1", "every_8", "drift", "drift_fb"],
                   configs=LABEL_CONFIGS),
    "partition": dict(protocols=["tree_cap", "mlp_local", "fedavg", "lpra"],
                      policies=["every_1", "every_4", "drift"],
                      configs=PART_CONFIGS),
    "clientfixed": dict(protocols=["tree_cap", "mlp_local", "fedavg", "lpra"],
                        policies=["every_1", "every_4", "drift"],     # every_4 added so that the budget matches the partition set
                        configs=CLIENT_CONFIGS),
}


def ref_seconds(protocol, policy, set_name, cfg_name):
    s = REF_SECONDS[protocol][policy]
    if set_name == "clientfixed":
        s *= 2.0                                   # twice the flows per window
    return s


# ------------------------------------------------------------------------------------------------ #
def find_csv_dir(dataset):
    """Look for the raw CSV files under data/ only; anywhere else, pass --cicids-dir."""
    probe = "Monday-WorkingHours.pcap_ISCX.csv" if dataset == "cic2017" else "*TrafficForML_CICFlowMeter.csv"
    hits = sorted(glob.glob(os.path.join(ROOT, "data", "**", probe), recursive=True))
    return os.path.dirname(hits[0]) if hits else None


def job_path(out_dir, set_name, cfg_name, protocol, policy, seed):
    return os.path.join(out_dir, set_name, f"replay_{cfg_name}_{protocol}_{policy}_s{seed}.json")


def run_one(job):
    """Worker: one replay. Returns (job, seconds, error-or-None). Never raises."""
    set_name, cfg_name, protocol, policy, seed, cfg = job
    t0 = time.time()
    try:
        from sustain.chrono import replay
        from poc.federated import partition
        import numpy as np
        kw = {}
        if set_name in ("partition", "clientfixed"):
            k, dom, spd = (PART_CONFIGS if set_name == "partition" else CLIENT_CONFIGS)[cfg_name]
            data = load_cache(cache_path(cfg["cache_dir"] if spd == 160000 else cfg["out_dir"], seed, spd,
                                         8, cfg["dataset"]))
            parts = partition(data["ytype"], k, "non-iid", seed, dom)
            dist = np.empty(len(data["y"]), dtype=np.int8)
            for i, p in enumerate(parts):
                dist[p] = i
            data["district"] = dist
            data["meta"]["k"] = k
        else:
            data = load_cache(cache_path(cfg["cache_dir"], seed, 160000, 8, cfg["dataset"]))
            kw = dict(SETS[set_name]["configs"][cfg_name])
        r = replay(data, protocol, policy, w_init=16, seed=seed, rounds=5, local_epochs=2, delta=0.05,
                   standardise_inplace=True, record_detail=True, **kw)
        r["machine"] = machine_info()
        r["args"] = dict(set=set_name, config=cfg_name, protocol=protocol, policy=policy, seed=seed,
                         dataset=cfg["dataset"], replay_kwargs=kw,
                         partition=(PART_CONFIGS.get(cfg_name) or CLIENT_CONFIGS.get(cfg_name)))
        out = job_path(cfg["out_dir"], set_name, cfg_name, protocol, policy, seed)
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            json.dump(r, f, indent=1, default=float)
        os.replace(tmp, out)
        return job, time.time() - t0, None
    except Exception as e:
        import traceback
        return job, time.time() - t0, traceback.format_exc(limit=4) + str(e)


def build_clientfixed_caches(a, log):
    from sustain.windows import load_windows, load_windows_2018
    todo = [sd for sd in a.seeds if not os.path.exists(cache_path(a.out_dir, sd, 320000, 8, a.dataset))]
    if not todo:
        return True
    csv_dir = a.cicids_dir or find_csv_dir(a.dataset)
    if not csv_dir:
        log("clientfixed needs the raw CSV files: pass --cicids-dir /path/to/the/csv/folder")
        return False
    log(f"clientfixed: building 320,000-flow-per-day windows for seeds {todo} from {csv_dir} ...")
    t0 = time.time()
    if a.dataset == "cic2018":
        # one seed per pass: five seeds at once would need about 14 GB at 320,000 flows per day
        for sd in todo:
            out = load_windows_2018(csv_dir, sample_per_day=320000, windows_per_day=8, seeds=[sd], verbose=False)
            _save_cache(cache_path(a.out_dir, sd, 320000, 8, a.dataset), out[sd], a.out_dir, sd)
            del out
            log(f"  cache for seed {sd} written ({hms(time.time() - t0)} so far)")
    else:
        for sd in todo:
            d = load_windows(csv_dir, sample_per_day=320000, windows_per_day=8, seed=sd, verbose=False)
            _save_cache(cache_path(a.out_dir, sd, 320000, 8, a.dataset), d, a.out_dir, sd)
    log(f"clientfixed caches built in {hms(time.time() - t0)}")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", choices=["cic2017", "cic2018"], default="cic2017")
    ap.add_argument("--sets", nargs="*", default=["family", "labels", "partition", "clientfixed"])
    ap.add_argument("--seeds", type=int, nargs="*", default=[42, 43, 44, 45, 46])
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--cache-dir", default=None)
    ap.add_argument("--cicids-dir", default=None)
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    a.cache_dir = os.path.abspath(a.cache_dir or os.path.join(
        ROOT, "results_sustain" if a.dataset == "cic2017" else "results_sustain_cic2018"))
    a.out_dir = os.path.abspath(a.out_dir or os.path.join(ROOT, "results_revision", a.dataset + ("_quick" if a.quick else "")))
    os.makedirs(a.out_dir, exist_ok=True)
    for s in a.sets:
        if s not in SETS:
            sys.exit(f"unknown set {s!r}; choose from {list(SETS)}")
        os.makedirs(os.path.join(a.out_dir, s), exist_ok=True)
    if a.quick:
        a.seeds = a.seeds[:1]
    log = Log(os.path.join(a.out_dir, "run_revision.log"))
    log("=" * 80)
    log(f"run_revision.py started: {a.dataset}, sets {a.sets}, seeds {a.seeds}, {a.workers} worker(s)"
        + ("; QUICK smoke test" if a.quick else ""))
    log(f"machine: {machine_info()}")
    missing = [sd for sd in a.seeds if not os.path.exists(cache_path(a.cache_dir, sd, 160000, 8, a.dataset))]
    if missing:
        log(f"ABORT: window caches for seeds {missing} not found in {a.cache_dir} "
            f"(pass --cache-dir to the results folder of the submitted run)")
        sys.exit(1)
    if "clientfixed" in a.sets and not a.quick:
        if not build_clientfixed_caches(a, log):
            sys.exit(1)

    seeds = a.seeds
    jobs, skipped = [], 0
    for s in a.sets:
        if a.quick and s == "clientfixed":
            continue
        spec = SETS[s]
        protos = (["fedavg"] if "fedavg" in spec["protocols"] else spec["protocols"][:1]) if a.quick else spec["protocols"]
        pols = ["every_1", "drift", "drift_fb"] if a.quick and s != "partition" else spec["policies"]
        pols = [p for p in pols if p in spec["policies"]] or spec["policies"][:2]
        for cfg_name in spec["configs"]:
            for seed in seeds:
                for p in protos:
                    for pol in pols:
                        if os.path.exists(job_path(a.out_dir, s, cfg_name, p, pol, seed)):
                            skipped += 1; continue
                        jobs.append((s, cfg_name, p, pol, seed,
                                     dict(cache_dir=a.cache_dir, out_dir=a.out_dir, dataset=a.dataset)))
    scale = (64 if a.dataset == "cic2018" else 24) / 24.0
    weight = lambda j: ref_seconds(j[2], j[3], j[0], j[1]) * scale
    jobs.sort(key=weight, reverse=True)
    total_w = sum(weight(j) for j in jobs)
    n_total = len(jobs) + skipped
    log(f"replays: {len(jobs)} to run, {skipped} already done; first estimate about "
        f"{hms(total_w / a.workers)} -> finish around {clock(time.time() + total_w / a.workers)}")
    if not jobs:
        log("nothing to do"); return
    t_start = time.time()
    done_w, done_n, done_secs, failed = 0.0, 0, 0.0, []

    def report():
        elapsed = time.time() - t_start
        speed = done_secs / done_w if done_w > 0 else 1.0
        remaining = max(total_w * speed - elapsed * a.workers, 0.0) / a.workers
        log(f"progress {skipped + done_n}/{n_total} = {100.0 * (skipped + done_n) / n_total:5.1f} % | "
            f"elapsed {hms(elapsed)} | remaining about {hms(remaining)} | finish around {clock(time.time() + remaining)}")

    ctx = mp.get_context("spawn")
    last_done = t_start
    with ctx.Pool(processes=a.workers, maxtasksperchild=1) as pool:      # a fresh process per replay
        pending = [(j, pool.apply_async(run_one, (j,))) for j in jobs]
        last = time.time()
        while pending:
            still = []
            for job0, res in pending:
                if res.ready():
                    job, secs, err = res.get()
                    done_n += 1; last_done = time.time()
                    if not err:                       # calibrate the speed on successful replays only
                        done_w += weight(job); done_secs += secs
                    tag = f"{job[0]:11s} {job[1]:8s} {job[2]:9s} {job[3]:8s} seed {job[4]}"
                    if err:
                        failed.append(job); log(f"FAILED  {tag} after {hms(secs)}:\n{err}")
                    else:
                        log(f"done    {tag} in {hms(secs)}")
                    report(); last = time.time()
                else:
                    still.append((job0, res))
            pending = still
            if pending and time.time() - last >= 60:
                report(); last = time.time()
            # a worker that the OS killed (out of memory) never reports back: give up when the pool
            # has been silent for far longer than the heaviest pending job should take on this machine
            if pending:
                speed = max(done_secs / done_w, 1.0) if done_w > 0 else 1.0
                limit = 20 * speed * max(weight(j) for j, _ in pending) + 1800
                if time.time() - last_done > limit:
                    log("ABORT: no replay has finished for a very long time (a worker was probably killed for "
                        "lack of memory); check free memory, use fewer --workers and re-run to resume")
                    pool.terminate(); sys.exit(3)
            if pending:
                time.sleep(2)
    log(f"finished: {done_n - len(failed)} ok, {len(failed)} failed, {hms(time.time() - t_start)} elapsed")
    if failed:
        log("re-run the same command to retry the failed replays (finished ones are kept)")
        sys.exit(2)
    log(f"ALL DONE; results in {a.out_dir}")


if __name__ == "__main__":
    mp.freeze_support()
    try:
        main()
    except KeyboardInterrupt:
        print("\ninterrupted; finished replays are kept -- run the same command again to resume", flush=True)
        sys.exit(130)
