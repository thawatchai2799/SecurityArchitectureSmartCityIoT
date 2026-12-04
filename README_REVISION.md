# Revision experiments

Additional replays and measurements requested in the first review round. None of them changes a
result of the submitted study: with default arguments `sustain/chrono.py` reproduces every replay of
v19 exactly.

## Replays (on the x86 host of the submitted run)

```
python run_revision.py --dataset cic2017 --quick      # smoke test, a few minutes
python run_revision.py --dataset cic2017              # all sets
python run_revision.py --dataset cic2018 --sets family labels partition
python run_revision.py --dataset cic2018 --sets clientfixed --workers 2
```

| set | what changes | protocols x policies |
|---|---|---|
| family | nothing (baseline with per-family and per-district accounting) | 5 x 5 |
| labels | label delay 1, 2, 8 windows; 50 % random labels; benign-by-default labels | 2 x 4 |
| partition | owner share 0.5 and 0.9 at K = 5; K = 10 at fixed total traffic | 4 x 3 |
| clientfixed | K = 10 at fixed traffic per district (320,000 flows per day) | 4 x 2 |

Window caches are reused from `results_sustain` / `results_sustain_cic2018`; results are written to
`results_revision/<dataset>/<set>/`. The run is resumable.

## Wall-clock span of the 2018 windows

```
python tools/window_times_2018.py --cicids-dir /path/to/cic2018/csv
```

## On-device energy

```
python tools/export_pi_bundle.py                                   # on the x86 host
python tools/pi_bench.py --bundle pi_bundle_cic2017_s42.npz --device "x86 host" --no-meter
# copy tools/pi_bench.py and the bundle to the board, then on the board:
python pi_bench.py --bundle pi_bundle_cic2017_s42.npz --device "Raspberry Pi 4 Model B 4GB"
```
The board is powered through an inline USB power meter; the script asks for the meter's cumulative
energy reading at the start and end of every block and subtracts the idle power measured in the
neighbouring idle blocks.

## Producing the revision tables, figures and supplementary sheets

After the four experiment sets have run on both captures (`results_revision/cic2017`, `results_revision/cic2018`),
the on-device benchmark has been recorded (`pi_meter_run1.json`) and the host timing taken (`results_revision/x86_bench.json`):

    python tools/analyse_revision.py --results results_revision --pi results_revision/pi/pi_meter_run1.json \
        --x86 results_revision/x86_bench.json --out analysis_revision
    python tools/make_revision_figures.py --tables analysis_revision --pi results_revision/pi/pi_meter_run1.json
    python tools/make_revision_schematics.py --results results_revision --out analysis_revision/figures
    python tools/make_revision_supplementary.py --tables analysis_revision --results results_revision \
        --pi results_revision/pi/pi_meter_run1.json --pi2 results_revision/pi/pi_meter_run2.json --ambient-c 29.1 \
        --x86 results_revision/x86_bench.json --out Supplementary_revision_sheets.xlsx \
        [--base <the submitted workbook>]

`analysis_revision/README.md` summarises the headline numbers; every table of the revised manuscript is one of the
CSV files T1-T8 (or a subset of its rows), and every new figure is `analysis_revision/figures/figR*.png`.

## Released result files (tag v3.1-revision)

The replay results are not stored in the git tree; they are attached to the GitHub release `v3.1-revision`:

- `results_revision_v3.1.zip` - `results_revision/`: the 1,130 replay files (`replay_*.json`, 565 per capture, in
  `family/`, `labels/`, `partition/` and `clientfixed/`), the window tables and wall-clock spans, the run logs, the
  x86 timing (`x86_bench.json`) and the two Raspberry Pi measurement runs (`pi/`: run 1, and run 2 with the 1-second
  meter and clock/throttle logs). The window caches `windows_s*_320000x8.npz` (about 113 MB each) are not included;
  `run_revision.py` rebuilds them from the public captures.
- `analysis_revision_v3.1.zip` - `analysis_revision/`: the tables T0-T8 written by `tools/analyse_revision.py`, the
  Pi parameter files and the figures `figR*.png`.

Unzip both in the repository root; the commands above then reproduce every table, figure and supplementary sheet.
