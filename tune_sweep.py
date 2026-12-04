"""Sweep each power mode and record which settings stay in force over time.

For every mode: switch to it the normal way (the service then applies that
mode's tuning ~3 s later), then take readings at fixed times. Each reading shows
the power limits the SMU enforces, boost, the clock range, the Lenovo firmware's
own power-limit settings and the firmware mode. A row marked with ! differs
from what the mode's tuning asks for.

Everything is also written to a log file next to this script.
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import kbdlight_core as core

FW_ATTRS = Path("/sys/class/firmware-attributes/lenovo-wmi-other-0/attributes")
SAMPLES_S = (6, 15, 30, 60, 120, 180)


def _fw_limits():
    try:
        return tuple(int((FW_ATTRS / a / "current_value").read_text())
                     for a in ("ppt_pl1_spl", "ppt_pl2_sppt", "ppt_pl3_fppt"))
    except (OSError, ValueError):
        return None


def _expected(mode, tuning):
    t = tuning[mode]
    lim = (t["sustained"], t["slow"], t["fast"]) if t["enabled"] else None
    lo, hi, boost = core.clock_targets(mode, tuning)
    if not boost:
        hi = min(hi, 3600)  # boost off caps the CPU at its base clock
    return lim, lo, hi, boost


def _reading(expect):
    lim, lo, hi, boost = expect
    live = core.live_limits()
    cur = (core.current_min_clock(), core.current_max_clock(), core.current_boost())
    bad = []
    if lim and live != lim:
        bad.append("limits")
    if abs(cur[0] - lo) > 1 or abs(cur[1] - hi) > 1:
        bad.append("clock")
    if cur[2] != boost:
        bad.append("boost")
    text = (f"SMU {live[0]}/{live[1]}/{live[2]} W" if live else "SMU ?")
    text += f"  clock {cur[0]}-{cur[1]}  boost {'on' if cur[2] else 'off'}"
    fw = _fw_limits()
    text += f"  | Lenovo {fw[0]}/{fw[1]}/{fw[2]} W" if fw else ""
    text += f"  firmware {core.lenovo_profile()}"
    return text, bad


def run(modes=None, load=False):
    src = core.current_source()
    modes = modes or [m for m in core.SOURCE_MODES[src]
                      if m != core.EXTREME or core.extreme_writable()]
    log_path = Path(__file__).resolve().parent / f"sweep-{datetime.now():%Y%m%d-%H%M%S}.log"
    log = open(log_path, "w")

    def out(msg=""):
        print(msg, flush=True)
        log.write(msg + "\n")
        log.flush()

    tuning = core.load_tuning(src)
    power = "AC" if core.on_ac_power() else "battery"
    out(f"Sweep on {power}, {'under full CPU load' if load else 'idle'}; "
        f"readings at {', '.join(map(str, SAMPLES_S))} s per mode (~{len(modes) * SAMPLES_S[-1] // 60} min)")
    loaders = []
    if load:
        n = os.cpu_count() or 1
        loaders = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(n)]
    summary = []
    try:
        for mode in modes:
            exp = _expected(mode, tuning)
            want = (f"{exp[0][0]}/{exp[0][1]}/{exp[0][2]} W" if exp[0] else "firmware limits")
            out(f"\n== {core.TUNING_LABELS[mode]}: want {want}, clock {exp[1]}-{exp[2]}, "
                f"boost {'on' if exp[3] else 'off'}")
            try:
                core.select_mode(mode)
            except (core.KbdLightError, ValueError) as e:
                out(f"   could not switch: {e}")
                summary.append((mode, "could not switch"))
                continue
            start = time.monotonic()
            failed_at = {}
            for t in SAMPLES_S:
                time.sleep(max(0, start + t - time.monotonic()))
                text, bad = _reading(exp)
                out(f"  {'!' if bad else ' '} {t:4}s  {text}")
                for b in bad:
                    failed_at.setdefault(b, t)
            if failed_at:
                summary.append((mode, ", ".join(f"{k} off from {v}s" for k, v in failed_at.items())))
            else:
                summary.append((mode, "everything stayed"))
    finally:
        for p in loaders:
            p.kill()
    out("\nSummary (the Fn+Q light colour has to be checked by eye):")
    for mode, result in summary:
        out(f"  {core.TUNING_LABELS[mode]:12} {result}")
    out(f"\nLog: {log_path}")
    log.close()
    return all(r == "everything stayed" for _, r in summary)
