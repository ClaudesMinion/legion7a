"""Check that a Curve Optimizer offset really changes core voltage.

Pins one core to a fixed clock with a steady load, reads the SMU power table at
CO 0, applies the test offset, reads again, then restores everything. Fields in
the voltage range that drop by more than a few mV are reported: with CO working,
the core voltage at the same clock goes down by a few mV per count.
"""

import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import kbdlight_core as core

PM_TABLE = Path("/sys/kernel/ryzen_smu_drv/pm_table")


def _table():
    b = PM_TABLE.read_bytes()
    return struct.unpack("<%df" % (len(b) // 4), b)


def _avg_table(reads=10, gap=0.2):
    rows = []
    for _ in range(reads):
        rows.append(_table())
        time.sleep(gap)
    return [sum(col) / len(col) for col in zip(*rows)]


def _sudo(*args):
    r = subprocess.run(["sudo", "-n", core.tool_path(args[0]), *args[1:]], capture_output=True, text=True)
    if r.returncode != 0:
        raise core.KbdLightError(f"{args[0]} failed: {(r.stderr or r.stdout).strip()}")
    return r.stdout


def _read(cpu, name):
    return int(Path(f"/sys/devices/system/cpu/cpu{cpu}/cpufreq/{name}").read_text())


def run(steps=-10, mhz=3000, cpu=2, settle=3.0):
    if not core.UNDERVOLT_MIN <= steps < 0:
        raise ValueError(f"steps must be between {core.UNDERVOLT_MIN} and -1")
    orig_min, orig_max = _read(cpu, "scaling_min_freq"), _read(cpu, "scaling_max_freq")
    load = None
    print(f"Test: core {cpu} fixed at {mhz} MHz under load, CO 0 vs CO {steps}")
    try:
        # Raise max first, then min, so min never exceeds max.
        _sudo("cpupower", "-c", str(cpu), "frequency-set", "-u", f"{mhz}MHz")
        _sudo("cpupower", "-c", str(cpu), "frequency-set", "-d", f"{mhz}MHz")
        load = subprocess.Popen(["taskset", "-c", str(cpu), sys.executable, "-c", "while True: pass"])

        _sudo("ryzenadj", "--set-coall=0")
        time.sleep(settle)
        f0 = _read(cpu, "scaling_cur_freq")
        a = _avg_table()

        _sudo("ryzenadj", f"--set-coall={0x100000 + steps}")
        time.sleep(settle)
        f1 = _read(cpu, "scaling_cur_freq")
        b = _avg_table()
    finally:
        if load:
            load.kill()
        _sudo("cpupower", "-c", str(cpu), "frequency-set", "-d", f"{orig_min // 1000}MHz")
        _sudo("cpupower", "-c", str(cpu), "frequency-set", "-u", f"{orig_max // 1000}MHz")
        # Put back whatever the current mode's tuning says (CO 0 if none). The test
        # changed the undervolt behind the record's back, so make it resend.
        try:
            core.forget_undervolt()
            core.apply_tuning()
        except core.KbdLightError as e:
            print(f"warning: restore failed: {e}")

    print(f"Core {cpu} clock: {f0 // 1000} MHz at CO 0, {f1 // 1000} MHz at CO {steps}")
    hits = []
    for i, (x, y) in enumerate(zip(a, b)):
        if 0.4 <= x <= 1.6 and 0.4 <= y <= 1.6 and (x - y) > 0.004:
            hits.append((i, x, y))
    if not hits:
        print("No voltage-range field dropped by more than 4 mV: CO did NOT measurably change voltage.")
        return False
    print("Fields that dropped (likely core voltages):")
    for i, x, y in hits:
        print(f"  [{i:4}] {x:.4f} V -> {y:.4f} V  ({(y - x) * 1000:+.1f} mV)")
    print(f"CO {steps} is changing voltage on the chip.")
    return True
