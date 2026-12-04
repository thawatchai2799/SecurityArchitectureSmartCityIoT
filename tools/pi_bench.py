#!/usr/bin/env python3
"""
pi_bench.py -- on-device energy and run time of the re-training workloads of the replay.

Run it on the gateway board with an inline USB power meter between the power supply and the board,
and once on the x86 host of the replays (with --no-meter) to obtain the slowdown factor of the
board for each workload.

    # on the board (keyboard, mouse and monitor unplugged; started over SSH):
    python tools/pi_bench.py --bundle pi_bundle_cic2017_s42.npz --device "Raspberry Pi 4 Model B 4GB"
    # on the x86 host of the replays:
    python tools/pi_bench.py --bundle pi_bundle_cic2017_s42.npz --device "x86 host" --no-meter

Workloads (one district's share of a re-training event, as in the replay)
    tree_refit   depth-8 decision tree fitted on the district's 160,000-flow capped history
    mlp_update   two local epochs of the MLP(32,16) on one window of the district's new flows
                 (one round of a FedAvg client, and one continual update of the edge MLP)
    inference    the tree and the MLP scoring one window of the district's flows

If the meter shows energy in mWh, pass --meter-unit mwh.

Automatic meter readout (--meter-usb): the FNIRSI FNB58's "PC" port (micro-USB) connected to a
USB port of the board streams voltage and current at 100 samples per second over USB HID
(/dev/hidraw*, VID:PID 2e3c:5558; the protocol is the one documented by the open-source FNB58
loggers: 64-byte reports, commands AA 81 / AA 82 / AA 83, data reports AA 04 with four 15-byte
samples). With --meter-usb nothing is typed: a block's energy is the mean electrical power of the
samples inside the block times the block's duration, so lost reports do not under-count; the
one-second means are written to <out>_meter.csv and every block records its sample count and
coverage. The device node must be readable (sudo chmod 666 /dev/hidrawN, or a udev rule).

Clock and throttle monitor: on a Raspberry Pi the script refuses to start while the board's sticky
throttle flags are set (vcgencmd get_throttled != 0x0; reboot the board, with nothing but the power
lead attached, to clear them), and during the run a background thread samples the ARM clock, the
core voltage, the throttle flags and the temperature once per second into pi_monitor_<out>.csv.
Every block then records the fraction of its samples at the nominal clock, the lowest clock, the
lowest core voltage and the union of the throttle flags seen while the workload ran, so that the
record itself shows whether the board was throttled during the measurement. --allow-throttled
skips the start check (not recommended for a measurement that will be reported).

Protocol with a meter: idle and workload blocks alternate (idle, tree, idle, mlp, idle, inference)
and the sequence is repeated --reps times. At the start and end of every block the script asks for
the meter's cumulative energy reading (Wh, as shown on the meter) and records the time. The energy
of one operation is the block's energy minus the idle energy over the same duration (the mean
power of the neighbouring idle blocks), divided by the number of operations in the block.

Writes pi_bench_<device>.json with every block, every reading and the per-operation results.
"""
import os
import sys
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"                     # one core, as in the replays
import re
import json
import time
import argparse
import platform
import subprocess
import glob
import struct
import select
import threading
import warnings
warnings.filterwarnings("ignore")
import numpy as np
from sklearn.tree import DecisionTreeClassifier
from sklearn.neural_network import MLPClassifier

CLASSES = np.array([0, 1])


def now():
    return time.strftime("%H:%M:%S")


def board_info():
    info = dict(platform=platform.platform(), machine=platform.machine(), python=platform.python_version(),
                cpu_count=os.cpu_count())
    try:
        import sklearn
        info["numpy"], info["sklearn"] = np.__version__, sklearn.__version__
    except Exception:
        pass
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("Model") or line.startswith("model name"):
                info["model"] = line.split(":", 1)[1].strip()
    except OSError:
        pass
    try:
        info["mem_total_kb"] = int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1))
    except Exception:
        pass
    return info


def vcgencmd(*args):
    try:
        return subprocess.run(["vcgencmd", *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return None


def throttled_bits(s):
    """Integer value of a 'throttled=0x50000' string; None if unreadable."""
    m = re.search(r"0x([0-9a-fA-F]+)", s or "")
    return int(m.group(1), 16) if m else None


def read_sysfs(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def sample_clock_mhz():
    """Measured ARM clock in MHz. cpuinfo_cur_freq (kHz) asks the firmware for the real rate but is
    readable by root only; scaling_cur_freq is just the governor's request (policy->cur), which the
    firmware's own throttling does not change, so it is the last resort."""
    v = read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_cur_freq")
    if v and v.isdigit():
        return int(v) / 1000.0
    m = re.search(r"=(\d+)", vcgencmd("measure_clock", "arm") or "")
    if m:
        return int(m.group(1)) / 1e6
    v = read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq")
    return int(v) / 1000.0 if v and v.isdigit() else None


def clock_source():
    if (read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_cur_freq") or "").isdigit():
        return "sysfs cpuinfo_cur_freq"
    if re.search(r"=(\d+)", vcgencmd("measure_clock", "arm") or ""):
        return "vcgencmd measure_clock arm"
    if (read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq") or "").isdigit():
        return "sysfs scaling_cur_freq (governor request, blind to firmware throttling)"
    return None


def sample_temp_c():
    v = read_sysfs("/sys/class/thermal/thermal_zone0/temp")
    if v and v.lstrip("-").isdigit():
        return int(v) / 1000.0
    m = re.search(r"temp=([\d.]+)", vcgencmd("measure_temp") or "")
    return float(m.group(1)) if m else None


def sample_volts():
    m = re.search(r"volt=([\d.]+)", vcgencmd("measure_volts", "core") or "")
    return float(m.group(1)) if m else None


class Monitor(threading.Thread):
    """Samples clock / voltage / throttle flags / temperature once per second into a CSV and keeps
    the samples of the current block for its summary. Runs on another core than the workload
    (the workload is pinned to one thread by the BLAS variables, not to a core, but the sampling
    costs well under 1 % of one core); it also runs during the idle blocks, so what it costs is
    subtracted with the idle power."""

    def __init__(self, path, nominal_mhz, interval=1.0):
        super().__init__(daemon=True)
        self.path, self.nominal, self.interval = path, nominal_mhz, interval
        self.block, self.samples, self.stop_flag = "startup", [], threading.Event()
        self.lock = threading.Lock()
        self.errors = 0
        self.f = open(path, "w")
        self.f.write("time,block,arm_mhz,core_volt,throttled,temp_c\n"); self.f.flush()

    def run(self):
        while not self.stop_flag.is_set():
            t = time.time()
            try:
                with self.lock:
                    blk = self.block
                mhz, volt, thr, temp = sample_clock_mhz(), sample_volts(), vcgencmd("get_throttled"), sample_temp_c()
                row = (t, blk, mhz, volt, thr, temp)
                with self.lock:
                    if self.block == blk:            # else the block ended while sampling: CSV only
                        self.samples.append(row)
                self.f.write(f"{t:.1f},{blk},{'' if mhz is None else f'{mhz:.0f}'},{'' if volt is None else volt},"
                             f"{(thr or '').replace('throttled=', '')},{'' if temp is None else f'{temp:.1f}'}\n"); self.f.flush()
            except Exception as e:                   # never let the monitor die silently mid-run
                self.errors += 1
                if self.errors <= 3:
                    print(f"\n[{now()}] monitor: sample failed ({e!r})", flush=True)
            self.stop_flag.wait(max(0.0, self.interval - (time.time() - t)))

    def start_block(self, name):
        with self.lock:
            self.block, self.samples = name, []

    def summary(self):
        with self.lock:
            rows = list(self.samples)
        mhz = [r[2] for r in rows if r[2] is not None]
        volts = [r[3] for r in rows if r[3] is not None]
        bits = [throttled_bits(r[4]) for r in rows if throttled_bits(r[4]) is not None]
        temps = [r[5] for r in rows if r[5] is not None]
        union = 0
        for b in bits:
            union |= b
        return dict(samples=len(rows),
                    frac_at_nominal_clock=(sum(1 for m in mhz if m >= 0.95 * self.nominal) / len(mhz)) if mhz else None,
                    min_arm_mhz=min(mhz) if mhz else None, max_arm_mhz=max(mhz) if mhz else None,
                    min_core_volt=min(volts) if volts else None,
                    throttled_union=f"0x{union:x}" if bits else None,
                    active_throttle_seen=bool(union & 0xF) if bits else None,
                    max_temp_c=max(temps) if temps else None)

    def stop(self):
        self.stop_flag.set(); self.join(timeout=15)   # a sample can take 3 x 5 s if vcgencmd hangs
        if not self.is_alive():
            self.f.close()


FNB58_INIT1 = b"\xaa\x81" + b"\x00" * 61 + b"\x8e"
FNB58_INIT2 = b"\xaa\x82" + b"\x00" * 61 + b"\x96"
FNB58_POLL = b"\xaa\x83" + b"\x00" * 61 + b"\x9e"
FNB58_SAMPLE_S = 0.01


def find_fnb58_hidraw():
    """The /dev/hidraw node whose uevent names the FNB58 (VID 2e3c, PID 5558)."""
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        # the HID device's uevent carries HID_ID=0003:00002E3C:00005558 and HID_NAME=FNIRSI FNB-58;
        # the USB interface one level up carries PRODUCT=2e3c/5558/200
        ue = ((read_sysfs(os.path.join(d, "device", "uevent")) or "") + "\n" +
              (read_sysfs(os.path.join(d, "device", "..", "uevent")) or "")).upper()
        if re.search(r"HID_ID=0003:0000 ?2E3C:0000 ?5558", ue.replace(" ", "")) or "2E3C/5558" in ue or "FNB-58" in ue:
            return "/dev/" + os.path.basename(d)
    return None


def decode_fnb58(data):
    """Four (voltage V, current A) samples of a data report, or None for any other report."""
    if len(data) < 62 or data[0] != 0xAA or data[1] != 0x04:
        return None
    out = []
    for i in range(4):
        off = 2 + 15 * i
        v = struct.unpack_from("<I", data, off)[0] / 100000.0
        c = struct.unpack_from("<I", data, off + 4)[0] / 100000.0
        out.append((v, c))
    return out


class UsbMeter(threading.Thread):
    """Reads the FNB58 stream and keeps (time, V, A) samples; writes one-second means to a CSV."""

    def __init__(self, path, csv_path, poll_s=1.0):
        super().__init__(daemon=True)
        self.path, self.poll_s = path, poll_s
        self.fd = os.open(path, os.O_RDWR)
        self.samples, self.lock, self.stop_flag = [], threading.Lock(), threading.Event()
        self.n_reports = self.n_bad = self.n_timeouts = 0
        self.last_report = None
        self.csv = open(csv_path, "w"); self.csv.write("time,v_mean,a_mean,w_mean,n\n"); self.csv.flush()
        self._sec_bucket = []

    def _write(self, cmd):
        for _ in range(5):
            try:
                os.write(self.fd, cmd); return True
            except OSError:
                time.sleep(0.15)
        return False

    def _init(self):
        for cmd in (FNB58_INIT1, FNB58_INIT2, FNB58_INIT2):
            self._write(cmd); time.sleep(0.05)

    def run(self):
        self._init()
        next_poll = time.time() + self.poll_s
        while not self.stop_flag.is_set():
            r, _, _ = select.select([self.fd], [], [], 2.0)
            now = time.time()
            if not r:
                self.n_timeouts += 1
                if self.last_report is None or now - self.last_report > 5:
                    self._init(); next_poll = now + self.poll_s
            else:
                try:
                    data = os.read(self.fd, 64)
                except OSError:
                    self.n_bad += 1; time.sleep(0.05); continue
                dec = decode_fnb58(data)
                if dec is None:
                    self.n_bad += 1
                else:
                    self.n_reports += 1; self.last_report = now
                    rows = [(now - (3 - i) * FNB58_SAMPLE_S, v, c) for i, (v, c) in enumerate(dec)]
                    with self.lock:
                        self.samples.extend(rows)
                    self._sec_bucket.extend(rows)
                    if self._sec_bucket and now - self._sec_bucket[0][0] >= 1.0:
                        b = self._sec_bucket; self._sec_bucket = []
                        n = len(b); vm = sum(x[1] for x in b) / n; am = sum(x[2] for x in b) / n
                        wm = sum(x[1] * x[2] for x in b) / n
                        self.csv.write(f"{b[0][0]:.2f},{vm:.4f},{am:.4f},{wm:.4f},{n}\n"); self.csv.flush()
            if now >= next_poll:
                self._write(FNB58_POLL); next_poll = now + self.poll_s

    def block(self, t0, t1):
        """Mean V, A, W over the samples inside [t0, t1], the energy in Wh and the sample coverage."""
        with self.lock:
            rows = [x for x in self.samples if t0 <= x[0] <= t1]
            # keep memory bounded: drop samples older than the block just summarised
            self.samples = [x for x in self.samples if x[0] > t1 - 1.0]
        n = len(rows)
        if n == 0:
            return dict(samples=0)
        vm = sum(x[1] for x in rows) / n; am = sum(x[2] for x in rows) / n
        wm = sum(x[1] * x[2] for x in rows) / n
        dur = max(t1 - t0, 1e-9)
        return dict(samples=n, coverage=n * FNB58_SAMPLE_S / dur, v_mean=vm, a_mean=am, w_mean=wm,
                    energy_wh=wm * dur / 3600.0, energy_wh_integrated=sum(x[1] * x[2] for x in rows) * FNB58_SAMPLE_S / 3600.0)

    def wait_for_stream(self, timeout=15.0):
        t = time.time()
        while time.time() - t < timeout:
            if self.n_reports >= 10:
                return True
            time.sleep(0.2)
        return False

    def stop(self):
        self.stop_flag.set(); self.join(timeout=5)
        try:
            self.csv.close(); os.close(self.fd)
        except OSError:
            pass


def nominal_clock_mhz():
    v = read_sysfs("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    return int(v) / 1000.0 if v else 1500.0


def read_meter(prompt, use_meter, unit="wh"):
    if not use_meter:
        return None, time.time()
    while True:
        try:
            s = input(f"[{now()}] {prompt} -- type the meter's energy reading in {unit.upper().replace('WH', 'Wh').replace('M', 'm')} and press Enter: ").strip()
        except EOFError:
            if sys.stdin.isatty():
                print("\n   end-of-input (Ctrl-D?) ignored; please type the reading"); continue
            print("\n   no interactive input available (run this in a terminal/tmux, or use --no-meter); "
                  "the blocks finished so far are in the output file"); sys.exit(1)
        v = parse_number(s)
        if v is None or v < 0:
            print("   please type a number, e.g. 0.01234")
            continue
        return (v / 1000.0 if unit == "mwh" else v), time.time()


def parse_number(s):
    """Tolerant reading of a typed meter value: accepts a trailing unit ('0.0123 Wh', '12.3mWh'),
    a decimal comma ('0,0123') and thousands separators ('1,234.5' or '1.234,5'); None if no number."""
    m = re.search(r"[-+]?\d[\d.,]*(?:[eE][-+]?\d+)?", s)
    if not m:
        return None
    num = m.group(0)
    if "," in num and "." in num:            # both present: the first kind is a thousands separator
        num = num.replace(",", "") if num.rfind(".") > num.rfind(",") else num.replace(".", "").replace(",", ".")
    elif "," in num:                         # a decimal comma
        num = num.replace(",", ".")
    try:
        return float(num)
    except ValueError:
        return None


def make_mlp(X, y, seed=42):
    m = MLPClassifier(hidden_layer_sizes=(32, 16), max_iter=1, warm_start=False, random_state=seed,
                      learning_rate_init=1e-3)
    for _ in range(10):                      # warm start, not timed: the initial-period model
        m.partial_fit(X, y, classes=CLASSES)
    return m


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--device", required=True, help="free text, e.g. 'Raspberry Pi 4 Model B 4GB'")
    ap.add_argument("--no-meter", action="store_true", help="time only (the x86 host)")
    ap.add_argument("--meter-usb", nargs="?", const="auto", default=None, metavar="HIDRAW",
                    help="read a FNIRSI FNB58 over its PC port automatically (/dev/hidrawN, default: auto-detect)")
    ap.add_argument("--block-min", type=float, default=10.0, help="minutes per block (with a meter)")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--ops", type=int, default=20, help="operations per workload without a meter")
    ap.add_argument("--meter-unit", choices=["wh", "mwh"], default="wh",
                    help="unit of the energy figure you type from the meter (default Wh)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--allow-throttled", action="store_true",
                    help="start even if the sticky throttle flags are set (not for a reported measurement)")
    ap.add_argument("--monitor-interval", type=float, default=1.0, help="seconds between clock/voltage samples")
    a = ap.parse_args()
    use_meter = not a.no_meter
    usb_meter = None
    if a.meter_usb and use_meter:
        path = find_fnb58_hidraw() if a.meter_usb == "auto" else a.meter_usb
        if not path:
            print(f"[{now()}] no FNB58 found on /dev/hidraw* (is the PC port connected? does lsusb show 2e3c:5558?)"); sys.exit(4)
        if not os.access(path, os.R_OK | os.W_OK):
            print(f"[{now()}] {path} is not readable/writable by this user: run 'sudo chmod 666 {path}' (or add a udev rule) and start again"); sys.exit(5)
        usb_meter_path = path
    z = np.load(a.bundle, allow_pickle=True)
    meta = json.loads(str(z["meta"]))
    Xh, yh, Xn, yn, Xi, yi = z["X_hist"], z["y_hist"], z["X_new"], z["y_new"], z["X_init"], z["y_init"]
    print(f"[{now()}] bundle: {meta}")
    board = board_info()
    board["throttled_before_run"] = vcgencmd("get_throttled")     # sticky bits: reboot the board before the run
    bits0 = throttled_bits(board["throttled_before_run"])
    if bits0 is not None and bits0 != 0 and not a.allow_throttled:
        print(f"[{now()}] the board reports {board['throttled_before_run']}: under-voltage or throttling has occurred "
              f"since boot. Reboot it with nothing but the power lead attached, check that 'vcgencmd get_throttled' "
              f"gives 0x0, and start again (or pass --allow-throttled to proceed anyway).")
        sys.exit(2)
    is_pi = "raspberry" in (board.get("model") or "").lower()
    if is_pi and bits0 is None and not a.allow_throttled:
        print(f"[{now()}] 'vcgencmd get_throttled' gave nothing usable (is the user in the 'video' group?); the "
              f"throttle check and the voltage/throttle columns of the monitor would be blank for the whole run. "
              f"Fix that, or pass --allow-throttled to proceed without them.")
        sys.exit(3)
    board["nominal_arm_mhz"] = nominal_clock_mhz()
    board["clock_source"] = clock_source()
    for k in ("scaling_governor", "scaling_max_freq"):
        board[k] = read_sysfs(f"/sys/devices/system/cpu/cpu0/cpufreq/{k}")
    print(f"[{now()}] monitor self-test: clock {sample_clock_mhz()} MHz ({board['clock_source']}), "
          f"core {sample_volts()} V, {board['throttled_before_run']}, {sample_temp_c()} C; nominal {board['nominal_arm_mhz']:g} MHz")
    if is_pi and (board["clock_source"] or "").startswith("sysfs scaling"):
        print(f"[{now()}] WARNING: only the governor's requested clock is readable; firmware throttling will not show in "
              f"the clock columns (the throttle flags still catch it)")
    print(f"[{now()}] warming up the models (not timed) ...")
    mlp = make_mlp(Xi, yi)
    tree = DecisionTreeClassifier(max_depth=8, random_state=42).fit(Xh, yh)

    def op_tree():
        DecisionTreeClassifier(max_depth=8, random_state=42).fit(Xh, yh)

    def op_mlp():
        for _ in range(2):                   # local_epochs = 2
            mlp.partial_fit(Xn, yn, classes=CLASSES)

    def op_infer():
        tree.predict(Xn); mlp.predict(Xn)

    workloads = [("tree_refit", op_tree), ("mlp_update", op_mlp), ("inference", op_infer)]
    out = dict(device=a.device, board=board, bundle=meta, with_meter=use_meter,
               block_min=a.block_min if use_meter else None, started=time.strftime("%Y-%m-%d %H:%M:%S"),
               blocks=[])
    out_path = a.out or ("pi_bench_" + re.sub(r"[^A-Za-z0-9]+", "_", a.device).strip("_") + ".json")

    def save():
        with open(out_path + ".tmp", "w") as f:
            json.dump(out, f, indent=1)
        os.replace(out_path + ".tmp", out_path)      # never a half-written file after Ctrl-C

    if a.meter_usb and use_meter:
        usb_meter = UsbMeter(usb_meter_path, re.sub(r"\.json$", "", out_path) + "_meter.csv")
        usb_meter.start()
        print(f"[{now()}] USB meter on {usb_meter_path}: waiting for the stream ...")
        if not usb_meter.wait_for_stream():
            print(f"[{now()}] the FNB58 sent no data reports in 15 s (reports {usb_meter.n_reports}, other {usb_meter.n_bad}); "
                  f"unplug and replug its PC cable and start again"); sys.exit(6)
        t_chk = time.time(); time.sleep(2.0); chk = usb_meter.block(t_chk, time.time())
        print(f"[{now()}] meter self-test: {chk.get('samples', 0)} samples in 2 s, {chk.get('v_mean', 0):.3f} V, {chk.get('a_mean', 0):.3f} A, "
              f"{chk.get('w_mean', 0):.3f} W (coverage {100 * chk.get('coverage', 0):.0f} %)")
        out["meter"] = dict(kind="FNIRSI FNB58 via USB HID", path=usb_meter_path, csv=usb_meter.csv.name, sample_s=FNB58_SAMPLE_S)
    monitor = Monitor(re.sub(r"\.json$", "", out_path) + "_monitor.csv", board["nominal_arm_mhz"], a.monitor_interval)
    monitor.start()
    out["monitor_csv"] = monitor.path

    def run_block(name, fn):
        temp0 = vcgencmd("measure_temp")                    # before the reading: outside both intervals
        if not monitor.is_alive():
            print(f"\n[{now()}] WARNING: the monitor thread is not running", flush=True)
        if usb_meter is not None:
            e0, t0 = None, time.time()
        else:
            e0, t0 = read_meter(f"START of block '{name}'", use_meter, a.meter_unit)
        monitor.start_block(name)
        c0, w0 = time.thread_time(), time.perf_counter()   # this thread only: the monitor's CPU is not the workload's
        n, op_wall = 0, []
        if fn is None:                                      # idle
            time.sleep(a.block_min * 60 if use_meter else 0)
        else:
            dl = time.perf_counter() + a.block_min * 60
            while (use_meter and time.perf_counter() < dl) or (not use_meter and n < a.ops):
                s = time.perf_counter(); fn(); op_wall.append(time.perf_counter() - s); n += 1
        cpu, wall = time.thread_time() - c0, time.perf_counter() - w0
        mon = monitor.summary()                      # the samples of the computing interval only
        monitor.start_block(name + "_reading")
        if usb_meter is not None:
            e1, t1 = None, time.time()
        else:
            e1, t1 = read_meter(f"END of block '{name}'", use_meter, a.meter_unit)
        while use_meter and usb_meter is None and e1 < e0:
            print(f"   the END reading ({e1}) is below the START reading ({e0}); please type it again")
            e1, t1 = read_meter(f"END of block '{name}'", use_meter, a.meter_unit)
        b = dict(name=name, n_ops=n, cpu_s=cpu, wall_s=wall, start=t0, end=t1,
                 e_start_wh=e0, e_end_wh=e1, temp_start=temp0, temp_end=vcgencmd("measure_temp"),
                 throttled=vcgencmd("get_throttled"), clock_arm_end=vcgencmd("measure_clock", "arm"),
                 op_wall_mean_s=float(np.mean(op_wall)) if op_wall else None,
                 op_wall_sd_s=float(np.std(op_wall)) if op_wall else None,
                 op_cpu_mean_s=cpu / n if n else None, monitor=mon)
        if use_meter and usb_meter is not None:
            m = usb_meter.block(t0, t1)
            b["meter"] = m
            if m.get("samples", 0) == 0:
                print(f"[{now()}] WARNING: no meter samples in block '{name}'"); b["energy_wh"] = None; b["mean_power_w"] = None
            else:
                b["energy_wh"] = m["energy_wh"]; b["mean_power_w"] = m["w_mean"]
        elif use_meter:
            b["energy_wh"] = e1 - e0
            b["mean_power_w"] = (e1 - e0) * 3600.0 / max(t1 - t0, 1e-9)
        out["blocks"].append(b); save()
        msg = f"[{now()}] {name}: {n} ops, cpu {cpu:.1f} s, wall {wall:.1f} s"
        if n:
            msg += f", {b['op_cpu_mean_s']:.3f} cpu-s per op"
        if use_meter and b.get("mean_power_w") is not None:
            msg += f", mean power {b['mean_power_w']:.3f} W"
            if usb_meter is not None:
                msg += f" ({b['meter']['samples']} meter samples, coverage {100 * b['meter']['coverage']:.0f} %)"
        if mon["samples"] and n:
            if mon["frac_at_nominal_clock"] is not None:
                msg += f"; clock at nominal {100 * mon['frac_at_nominal_clock']:.0f} % of samples, min {mon['min_arm_mhz']:.0f} MHz"
            else:
                msg += f"; clock not readable in {mon['samples']} samples"
            msg += f", throttled {mon['throttled_union']}"
        print(msg, flush=True)

    if use_meter:
        print(f"\n[{now()}] {a.reps} repetitions of idle/tree/idle/mlp/idle/inference, {a.block_min:g} min per block "
              f"(about {a.reps * 6 * a.block_min / 60:.1f} h). Keep the board otherwise untouched.\n")
    for r in range(a.reps if use_meter else 1):
        for name, fn in workloads:
            if use_meter:
                run_block("idle", None)
            run_block(name, fn)
    if use_meter:
        run_block("idle", None)

    # ---- per-operation results ------------------------------------------------------------------
    res = {}
    blocks = out["blocks"]
    for name, _ in workloads:
        rows = []
        for i, b in enumerate(blocks):
            if b["name"] != name:
                continue
            r = dict(n_ops=b["n_ops"], op_cpu_s=b["op_cpu_mean_s"], op_wall_s=b["op_wall_mean_s"])
            if use_meter and b.get("energy_wh") is not None:
                idle = [blocks[j]["mean_power_w"] for j in (i - 1, i + 1)
                        if 0 <= j < len(blocks) and blocks[j]["name"] == "idle" and blocks[j].get("mean_power_w") is not None]
                if not idle:
                    rows.append(r); continue
                p_idle = float(np.mean(idle))
                dur = b["end"] - b["start"]
                inc_wh = b["energy_wh"] - p_idle * dur / 3600.0
                # the interval between the two readings also holds the seconds spent typing the end
                # reading; idle power is subtracted over the whole interval, so that tail cancels,
                # and the incremental power is expressed over the active (computing) time only
                r.update(mean_power_w=b["mean_power_w"], idle_power_w=p_idle,
                         incremental_power_w=inc_wh * 3600.0 / max(b["wall_s"], 1e-9),
                         energy_per_op_wh=inc_wh / b["n_ops"] if b["n_ops"] else None)
            rows.append(r)
        keys = [k for k in rows[0] if any(r.get(k) is not None for r in rows)]
        vals = {k: [r[k] for r in rows if r.get(k) is not None] for k in keys}
        agg = {k: float(np.mean(v)) for k, v in vals.items() if v}
        agg["sd"] = {k: (float(np.std(v, ddof=1)) if len(v) > 1 else 0.0) for k, v in vals.items() if v}
        res[name] = dict(blocks=rows, mean=agg)
    if use_meter:
        idle_all = [b["mean_power_w"] for b in blocks if b["name"] == "idle" and b.get("mean_power_w") is not None]
        out["idle_power_w"] = dict(mean=float(np.mean(idle_all)), sd=float(np.std(idle_all, ddof=1)), n=len(idle_all))
    out["results"] = res
    monitor.stop()
    if usb_meter is not None:
        usb_meter.stop()
        out["meter"].update(reports=usb_meter.n_reports, other_reports=usb_meter.n_bad, read_timeouts=usb_meter.n_timeouts)
    act = [b for b in blocks if b["n_ops"] and b.get("monitor", {}).get("samples")]
    if act:
        allbits, any_bits = 0, False
        for b in act:
            v = throttled_bits(b["monitor"]["throttled_union"])
            if v is not None:
                allbits |= v; any_bits = True
        clk = [b for b in act if b["monitor"]["frac_at_nominal_clock"] is not None]
        out["monitor_summary"] = dict(
            active_blocks=len(act), blocks_with_clock=len(clk),
            frac_at_nominal_clock_min=min((b["monitor"]["frac_at_nominal_clock"] for b in clk), default=None),
            min_arm_mhz=min((b["monitor"]["min_arm_mhz"] for b in clk), default=None),
            min_core_volt=min((b["monitor"]["min_core_volt"] for b in act if b["monitor"]["min_core_volt"] is not None), default=None),
            throttled_union=f"0x{allbits:x}" if any_bits else None, active_throttle_seen=bool(allbits & 0xF) if any_bits else None,
            throttled_after_run=vcgencmd("get_throttled"))
    out["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save()
    print(f"\n[{now()}] results written to {out_path}")
    for name in res:
        m = res[name]["mean"]
        if "op_cpu_s" not in m:
            print(f"  {name:11s} no completed operation"); continue
        line = f"  {name:11s} {m['op_cpu_s']:.4f} cpu-s/op, {m['op_wall_s']:.4f} wall-s/op"
        if use_meter and "energy_per_op_wh" in m:
            line += f", +{m['incremental_power_w']:.3f} W over idle, {m['energy_per_op_wh'] * 1000:.4f} mWh/op"
        print(line)
    if use_meter:
        print(f"  idle power {out['idle_power_w']['mean']:.3f} W (sd {out['idle_power_w']['sd']:.3f}, {out['idle_power_w']['n']} blocks)")
    ms = out.get("monitor_summary")
    if ms:
        if ms["frac_at_nominal_clock_min"] is not None:
            print(f"  clock during the {ms['active_blocks']} workload blocks: at nominal in >= {100 * ms['frac_at_nominal_clock_min']:.0f} % "
                  f"of the samples of every block, minimum {ms['min_arm_mhz']:.0f} MHz")
        else:
            print(f"  clock not readable during the {ms['active_blocks']} workload blocks")
        print(f"  throttle flags seen {ms['throttled_union']} (active throttling: {'YES' if ms['active_throttle_seen'] else 'no'}); "
              f"after the run {ms['throttled_after_run']}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\ninterrupted; the blocks finished so far are saved in the output file")
        sys.exit(130)
