"""Core of kbdlight: talk to a HID LampArray keyboard and manage AC/battery profiles.

The Legion 7 15ASH11 keyboard controller (ITE 048d:c115) exposes a standard
HID LampArray interface (usage page 0x59, the protocol behind Windows
"Dynamic Lighting"). We use it through /dev/hidrawN feature reports, so no
third-party libraries are needed.
"""

import fcntl
import json
import os
import re
import struct
import sys
from pathlib import Path

PREFERRED_VID = 0x048D
PREFERRED_PID = 0xC115

LAMPARRAY_PAGE = 0x59
# LampArray collection usages -> what we call them
USAGE_ATTRIBUTES = 0x02       # LampArrayAttributesReport (get)
USAGE_RANGE_UPDATE = 0x60     # LampRangeUpdateReport (set)
USAGE_CONTROL = 0x70          # LampArrayControlReport (set AutonomousMode)
DEFAULT_REPORT_IDS = {USAGE_ATTRIBUTES: 1, USAGE_RANGE_UPDATE: 5, USAGE_CONTROL: 6}

LAMP_UPDATE_COMPLETE = 0x01

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "kbdlight"
CONFIG_FILE = CONFIG_DIR / "config.json"

DRY_RUN = os.environ.get("KBDLIGHT_DRY_RUN") == "1"

# ---------------------------------------------------------------- supported hardware
# Built and tested only on the Lenovo Legion 7 15ASH11 (machine type 83V9) with
# an AMD Ryzen AI Max (Strix Halo) APU. The power-table fields, firmware modes,
# current limits and keyboard device are specific to it.
SUPPORTED_MODEL = "Lenovo Legion 7 15ASH11 (83V9, AMD Ryzen AI Max)"
SUPPORTED_PRODUCTS = {"83V9"}
VERIFIED_BIOS = "UACN28WW"  # every setting was checked on this BIOS (EC 1.27)


def bios_version() -> str:
    try:
        return Path("/sys/class/dmi/id/bios_version").read_text().strip()
    except OSError:
        return "?"


def machine_model() -> str:
    def dmi(name):
        try:
            return Path(f"/sys/class/dmi/id/{name}").read_text().strip()
        except OSError:
            return "?"
    return f"{dmi('sys_vendor')} {dmi('product_version')} ({dmi('product_name')})"


def model_supported() -> bool:
    try:
        return Path("/sys/class/dmi/id/product_name").read_text().strip() in SUPPORTED_PRODUCTS
    except OSError:
        return False


# The keyboard brightness has 8 steps (12.5 % each); stored as a percentage.
BRIGHTNESS_LEVELS = 8


def level_to_percent(level: int) -> int:
    return round(max(0, min(BRIGHTNESS_LEVELS, level)) * 100 / BRIGHTNESS_LEVELS)


def percent_to_level(percent: int) -> int:
    """Nearest step; anything above 0 is at least step 1."""
    if percent <= 0:
        return 0
    return max(1, round(percent * BRIGHTNESS_LEVELS / 100))


# The Fn+Q power light's brightness: 4 levels (its colour always follows the power
# mode). None = leave it as the firmware has it.
POWER_LIGHT_LEVELS = 4

DEFAULT_PROFILE = {"enabled": True, "builtin": False, "color": "#FFFFFF", "brightness": 100,
                   "power_light": None}
DEFAULT_CONFIG = {
    "profiles": {
        "ac": dict(DEFAULT_PROFILE),
        "battery": {"enabled": False, "builtin": False, "color": "#FFFFFF", "brightness": 30},
    }
}


class KbdLightError(Exception):
    pass


# ---------------------------------------------------------------- ioctl helpers

def _ioc(direction, nr, size):
    return (direction << 30) | (size << 16) | (ord("H") << 8) | nr


def _hidiocsfeature(size):
    return _ioc(3, 0x06, size)


def _hidiocgfeature(size):
    return _ioc(3, 0x07, size)


# ---------------------------------------------------------------- descriptor parsing

def parse_report_ids(descriptor: bytes) -> dict:
    """Map LampArray collection usages to their report IDs."""
    ids = {}
    usage_page = 0
    report_id = 0
    last_usage = None
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:  # long item
            if i + 1 >= len(descriptor):
                break
            i += 3 + descriptor[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 0x03]
        item_type = (prefix >> 2) & 0x03
        tag = prefix >> 4
        data = int.from_bytes(descriptor[i + 1:i + 1 + size], "little")
        i += 1 + size
        if item_type == 1:  # global
            if tag == 0x0:
                usage_page = data
            elif tag == 0x8:
                report_id = data
        elif item_type == 2:  # local
            if tag == 0x0:
                if size == 4:
                    last_usage = (data >> 16, data & 0xFFFF)
                else:
                    last_usage = (usage_page, data)
        elif item_type == 0:  # main
            if tag == 0xA and last_usage and last_usage[0] == LAMPARRAY_PAGE:
                ids.setdefault(last_usage[1], report_id)
            last_usage = None
    return ids


def descriptor_is_lamparray(descriptor: bytes) -> bool:
    # Top-level collection should be Usage Page 0x59, Usage 0x01 (LampArray)
    return descriptor[:2] == bytes([0x05, LAMPARRAY_PAGE])


# ---------------------------------------------------------------- device discovery

def _read_uevent(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text().splitlines():
            k, _, v = line.partition("=")
            out[k] = v
    except OSError:
        pass
    return out


def find_device():
    """Return (devnode, descriptor, vid, pid) of the LampArray keyboard, or None."""
    candidates = []
    for h in sorted(Path("/sys/class/hidraw").glob("hidraw*")):
        try:
            desc = (h / "device" / "report_descriptor").read_bytes()
        except OSError:
            continue
        if not descriptor_is_lamparray(desc):
            continue
        hid_id = _read_uevent(h / "device" / "uevent").get("HID_ID", "0:0:0").split(":")
        try:
            vid, pid = int(hid_id[1], 16), int(hid_id[2], 16)
        except (IndexError, ValueError):
            vid = pid = 0
        preferred = (vid, pid) == (PREFERRED_VID, PREFERRED_PID)
        candidates.append((not preferred, f"/dev/{h.name}", desc, vid, pid))
    if not candidates:
        return None
    candidates.sort()
    _, node, desc, vid, pid = candidates[0]
    return node, desc, vid, pid


# ---------------------------------------------------------------- device

class LampArray:
    def __init__(self):
        found = find_device()
        if not found:
            raise KbdLightError("No HID LampArray keyboard found under /sys/class/hidraw.")
        self.node, desc, self.vid, self.pid = found
        ids = dict(DEFAULT_REPORT_IDS)
        ids.update({k: v for k, v in parse_report_ids(desc).items() if k in ids})
        self.report_ids = ids
        self._fd = None
        self._lamp_count = None

    def __enter__(self):
        if not DRY_RUN:
            try:
                self._fd = os.open(self.node, os.O_RDWR)
            except PermissionError:
                raise KbdLightError(
                    f"No permission to open {self.node}. Install the udev rule "
                    "(see install.sh) and log out and back in, or replug."
                ) from None
        return self

    def __exit__(self, *exc):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _set_feature(self, payload: bytes):
        if DRY_RUN:
            print(f"[dry-run] SET_FEATURE {self.node}: {payload.hex(' ')}", file=sys.stderr)
            return
        buf = bytearray(payload)
        fcntl.ioctl(self._fd, _hidiocsfeature(len(buf)), buf)

    def _get_feature(self, report_id: int, size: int = 64) -> bytes:
        if DRY_RUN:
            # pretend 24 lamps
            return bytes([report_id]) + struct.pack("<H", 24) + bytes(size - 3)
        buf = bytearray(size)
        buf[0] = report_id
        n = fcntl.ioctl(self._fd, _hidiocgfeature(size), buf, True)
        return bytes(buf[:n] if isinstance(n, int) and n > 0 else buf)

    @property
    def lamp_count(self) -> int:
        if self._lamp_count is None:
            rid = self.report_ids[USAGE_ATTRIBUTES]
            data = self._get_feature(rid)
            count = struct.unpack_from("<H", data, 1)[0]
            if count == 0:
                raise KbdLightError("Keyboard reported 0 lamps.")
            self._lamp_count = count
        return self._lamp_count

    def set_autonomous(self, on: bool):
        rid = self.report_ids[USAGE_CONTROL]
        self._set_feature(bytes([rid, 1 if on else 0]))

    def fill(self, r: int, g: int, b: int, intensity: int = 255):
        rid = self.report_ids[USAGE_RANGE_UPDATE]
        payload = struct.pack(
            "<BBHHBBBB", rid, LAMP_UPDATE_COMPLETE, 0, self.lamp_count - 1, r, g, b, intensity
        )
        self._set_feature(payload)


# ---------------------------------------------------------------- profiles

def parse_hex(color: str):
    c = color.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
        raise ValueError(f"Bad hex colour: {color!r} (use e.g. #FF8800)")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def normalize_profile(p: dict) -> dict:
    out = dict(DEFAULT_PROFILE)
    out.update(p or {})
    out["brightness"] = level_to_percent(percent_to_level(max(0, min(100, int(out["brightness"])))))
    r, g, b = parse_hex(out["color"])
    out["color"] = f"#{r:02X}{g:02X}{b:02X}"
    out["enabled"] = bool(out["enabled"])
    out["builtin"] = bool(out["builtin"])
    try:
        pl = None if out["power_light"] is None else int(out["power_light"])
    except (TypeError, ValueError):
        pl = None
    out["power_light"] = pl if pl is None else max(1, min(POWER_LIGHT_LEVELS, pl))
    return out


def power_light_level():
    """The Fn+Q power light's brightness level (1-4), read through the root helper, or None."""
    import subprocess
    helper = root_helper(FAN_HELPER)
    if not helper:
        return None
    try:
        r = subprocess.run(["sudo", "-n", helper, "light", "get"], capture_output=True, text=True,
                           timeout=10)
        return int(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def set_power_light(level: int):
    """Set the Fn+Q power light's brightness (1-4). The firmware ignores it unless the
    BIOS setting for the power button light allows it."""
    import subprocess
    level = max(1, min(POWER_LIGHT_LEVELS, int(level)))
    helper = root_helper(FAN_HELPER)
    if not helper:
        raise KbdLightError(f"{FAN_HELPER} isn't installed, so the power light can't be set")
    if DRY_RUN:
        print(f"[dry-run] sudo -n {helper} light set {level}", file=sys.stderr)
        return
    try:
        r = subprocess.run(["sudo", "-n", helper, "light", "set", str(level)], capture_output=True,
                           text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise KbdLightError(f"power light: {e}") from None
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        if "password" in msg:
            msg = f"sudo needs the legion7a sudoers rule for {FAN_HELPER}"
        raise KbdLightError(f"power light: {msg or 'could not set it'}")


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        data = json.loads(CONFIG_FILE.read_text())
        for name in ("ac", "battery"):
            if name in data.get("profiles", {}):
                cfg["profiles"][name] = normalize_profile(data["profiles"][name])
    except FileNotFoundError:
        pass
    except (ValueError, OSError) as e:
        print(f"kbdlight: ignoring unreadable config ({e})", file=sys.stderr)
    return cfg


def save_config(cfg: dict):
    # Merge into the existing file so other sections (e.g. "tuning") are kept.
    try:
        data = json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        data = {}
    data.update(cfg)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


def on_ac_power() -> bool:
    """True if any mains adapter is online (no mains supply found -> assume AC)."""
    found_mains = False
    for ps in Path("/sys/class/power_supply").iterdir():
        try:
            if (ps / "type").read_text().strip() != "Mains":
                continue
            found_mains = True
            if (ps / "online").read_text().strip() == "1":
                return True
        except OSError:
            continue
    return not found_mains


def current_profile_name() -> str:
    return "ac" if on_ac_power() else "battery"


def apply_profile(profile: dict):
    p = normalize_profile(profile)
    with LampArray() as dev:
        if p["builtin"]:
            dev.set_autonomous(True)
            return
        dev.set_autonomous(False)
        if not p["enabled"] or p["brightness"] == 0:
            dev.fill(0, 0, 0, 0)
            return
        r, g, b = parse_hex(p["color"])
        k = p["brightness"] / 100.0
        dev.fill(round(r * k), round(g * k), round(b * k), 255)


def apply_current() -> str:
    name = current_profile_name()
    p = load_config()["profiles"][name]
    try:
        apply_profile(p)
    finally:  # the power light doesn't depend on the keyboard being found
        if p.get("power_light") is not None:
            try:
                set_power_light(p["power_light"])
            except KbdLightError as e:
                print(f"kbdlight: {e}", file=sys.stderr)
    return name


# ---------------------------------------------------------------- power mode
# Goes through the power-profiles D-Bus API (served here by tuned-ppd), the same
# switch KDE uses, so tuned, KDE and this app all agree. No root needed for the
# active session user (polkit: allow_active=yes).

PPD_BUS = "org.freedesktop.UPower.PowerProfiles"
PPD_PATH = "/org/freedesktop/UPower/PowerProfiles"
PPD_IFACE = "org.freedesktop.UPower.PowerProfiles"
POWER_MODES = ("power-saver", "balanced", "performance")
POWER_MODE_LABELS = {"power-saver": "Power saver", "balanced": "Balanced", "performance": "Performance"}


def _ppd_props():
    import dbus
    obj = dbus.SystemBus().get_object(PPD_BUS, PPD_PATH)
    return dbus.Interface(obj, "org.freedesktop.DBus.Properties")


def get_power_mode() -> str:
    try:
        return str(_ppd_props().Get(PPD_IFACE, "ActiveProfile"))
    except Exception as e:  # dbus.DBusException and friends
        raise KbdLightError(f"Power profiles service not available: {e}") from None


def available_power_modes():
    """The EC only offers Performance on AC (Fn+Q cycles 2 modes on battery, 3 on AC)."""
    return POWER_MODES if on_ac_power() else ("power-saver", "balanced")


def set_power_mode(mode: str):
    if mode not in POWER_MODES:
        raise ValueError(f"Unknown power mode {mode!r} (use {', '.join(POWER_MODES)})")
    if mode not in available_power_modes():
        raise KbdLightError(f"{POWER_MODE_LABELS[mode]} is only available on AC power")
    if DRY_RUN:
        print(f"[dry-run] set power mode {mode}", file=sys.stderr)
        return
    import dbus
    try:
        _ppd_props().Set(PPD_IFACE, "ActiveProfile", dbus.String(mode))
    except Exception as e:
        raise KbdLightError(f"Could not set power mode: {e}") from None


def tuned_profile_for(mode: str) -> str:
    """Which tuned profile tuned-ppd maps a power mode to right now (informational)."""
    import configparser
    cp = configparser.ConfigParser()
    cp.read(["/usr/lib/tuned/ppd.conf", "/etc/tuned/ppd.conf"])
    if not on_ac_power() and cp.has_option("battery", mode):
        return cp.get("battery", mode)
    return cp.get("profiles", mode, fallback="?")


def platform_profile() -> str:
    try:
        return Path("/sys/firmware/acpi/platform_profile").read_text().strip()
    except OSError:
        return "?"


# ---------------------------------------------------------------- Fn+Q sync
# Fn+Q changes only the Lenovo firmware handler (lenovo-wmi-gamezone). With amd-pmf
# also registered, the combined /sys/firmware/acpi/platform_profile then reads
# "custom", which tuned-ppd ignores. kbdlightd watches the Lenovo handler itself.

FIRMWARE_TO_POWER_MODE = {
    "low-power": "power-saver",
    "quiet": "power-saver",
    "balanced": "balanced",
    "balanced-performance": "performance",
    "performance": "performance",
    "max-power": "performance",
    # The firmware's own "custom" profile isn't used by the app (it caps the chip at
    # about 60 W whatever its limits say); kbdlightd moves the firmware off it.
    "custom": "performance",
}
FIRMWARE_UNUSED = "custom"


def lenovo_profile_path():
    for d in Path("/sys/class/platform-profile").glob("platform-profile-*"):
        try:
            if (d / "name").read_text().strip() == "lenovo-wmi-gamezone":
                return d / "profile"
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- Extreme mode
# The Lenovo firmware's "max-power" mode (purple Fn+Q light). powerprofilesctl and
# tuned only know three modes, so Extreme rides on top of "performance": switch
# to performance first, wait for tuned to finish writing the firmware, then set
# max-power on the Lenovo handler directly.

EXTREME = "extreme"
EXTREME_FIRMWARE = "max-power"
SPECIAL_FIRMWARE = {EXTREME: EXTREME_FIRMWARE}
# CPU temperature limit (Tctl, power-table field 18). Every firmware mode uses
# 100 C; Extreme lets you pick 60-100 C, sent with ryzenadj --tctl-temp.
TEMP_FIELD = 18
TEMP_DEFAULT = 100
TEMP_RANGE = (60, 100)


def live_temp_limit():
    try:
        b = Path("/sys/kernel/ryzen_smu_drv/pm_table").read_bytes()
        return round(struct.unpack_from(f"<{TEMP_FIELD + 1}f", b)[TEMP_FIELD])
    except (OSError, struct.error):
        return None


def lenovo_profile() -> str:
    path = lenovo_profile_path()
    try:
        return path.read_text().strip() if path else "?"
    except OSError:
        return "?"


def extreme_supported() -> bool:
    path = lenovo_profile_path()
    try:
        return bool(path) and EXTREME_FIRMWARE in (path.parent / "choices").read_text().split()
    except OSError:
        return False


def extreme_writable() -> bool:
    path = lenovo_profile_path()
    return bool(path) and os.access(path, os.W_OK)


def extreme_active() -> bool:
    return lenovo_profile() == EXTREME_FIRMWARE


def special_supported(mode) -> bool:
    path = lenovo_profile_path()
    try:
        return bool(path) and SPECIAL_FIRMWARE[mode] in (path.parent / "choices").read_text().split()
    except OSError:
        return False


class _TunedWaiter:
    """Wait for tuned's profile_changed D-Bus signal (no polling). Subscribe before
    triggering the switch, then call wait()."""

    def __init__(self, timeout_s=10):
        import dbus
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib

        self._GLib = GLib
        self._timeout_s = timeout_s
        self._loop = GLib.MainLoop()
        self._done = False
        self._bus = dbus.SystemBus(mainloop=DBusGMainLoop(), private=True)
        self._match = self._bus.add_signal_receiver(
            self._on_signal, signal_name="profile_changed",
            dbus_interface="com.redhat.tuned.control", path="/Tuned",
        )

    def _on_signal(self, *_):
        self._done = True
        self._loop.quit()

    def _on_timeout(self):
        self._loop.quit()
        return False

    def wait(self) -> bool:
        if not self._done:
            tid = self._GLib.timeout_add_seconds(self._timeout_s, self._on_timeout)  # safety cap
            self._loop.run()
            if self._done:
                self._GLib.source_remove(tid)
        self._match.remove()
        self._bus.close()
        return self._done


def set_extreme():
    return set_special(EXTREME)


def set_special(mode):
    """Switch to Extreme: it sits on top of power mode performance."""
    label = TUNING_LABELS[mode]
    if not special_supported(mode):
        raise KbdLightError(f"This firmware doesn't offer {label} mode")
    if not on_ac_power():
        raise KbdLightError(f"{label} is only available on AC power")
    if not extreme_writable() and not DRY_RUN:
        raise KbdLightError(
            f"No permission to set {label}: install 71-legion7a-extreme.rules (see install.sh)"
        )
    if DRY_RUN:
        print(f"[dry-run] set power mode performance, then {SPECIAL_FIRMWARE[mode]}", file=sys.stderr)
        return
    if get_power_mode() != "performance":
        set_power_mode("performance")
    lenovo_profile_path().write_text(SPECIAL_FIRMWARE[mode])


# ---------------------------------------------------------------- per-mode tuning
# Optional power limits and undervolt per mode, applied with ryzenadj (passwordless
# sudo is set up for it) on top of the firmware's own limits for that mode.

TUNING_MODES = ("power-saver", "balanced", "performance", EXTREME)
TUNING_LABELS = {**POWER_MODE_LABELS, EXTREME: "Extreme"}
# The firmware keeps adjusting these modes' limits itself (auto-tuning), so the
# app doesn't offer power limits for them; Extreme is the mode for fixed limits.
LIMITS_LOCKED = ("balanced", "performance")

# Measured from the SMU on AC (sustained, slow, fast) in watts.
FIRMWARE_LIMITS = {
    "power-saver": (45, 60, 71),
    "balanced": (55, 70, 81),
    "performance": (85, 100, 115),
    EXTREME: (120, 140, 160),
}
LIMIT_KEYS = ("sustained", "slow", "fast")
LIMIT_LABELS = {"sustained": "Sustained (STAPM)", "slow": "Slow PPT", "fast": "Fast PPT"}
LIMIT_RANGES = {"sustained": (15, 125), "slow": (15, 145), "fast": (15, 165)}  # firmware maxima
# Lowest limit the chip actually holds: on AC it won't go below ~23 W (it drew
# 22.9 W under load with 15 W set). Battery's floor is a guess until measured.
LIMIT_FLOOR = {"ac": 23, "battery": 15}


def limit_range(key, source="ac", mode=None):
    return LIMIT_FLOOR[source], LIMIT_RANGES[key][1]
# -20 was verified stable in extended testing; the range now reaches -35 to find this
# laptop's limit. Moving the slider only tests a value (2 s later); Save keeps it for boot.
UNDERVOLT_MIN = -35
RYZENADJ_FLAGS = {"sustained": "--stapm-limit", "slow": "--slow-limit", "fast": "--fast-limit"}


def _cpuinfo_mhz(name, fallback):
    try:
        return int(Path(f"/sys/devices/system/cpu/cpu0/cpufreq/{name}").read_text()) // 1000
    except (OSError, ValueError):
        return fallback


CLOCK_MIN_MHZ = _cpuinfo_mhz("cpuinfo_min_freq", 620)
# amd_pstate_max_freq is the real top clock; cpuinfo_max_freq shrinks while boost is off.
CLOCK_MAX_MHZ = _cpuinfo_mhz("amd_pstate_max_freq", 0) or _cpuinfo_mhz("cpuinfo_max_freq", 5151)


# --- GPU (amdgpu) -----------------------------------------------------------
# The graphics driver's own controls: a performance level and, with overdrive
# (on in recent kernels), a range for the GPU clock. These go through the driver,
# which coordinates with the chip's power controller itself (unlike ryzenadj).
GPU_LEVELS = ("auto", "low", "high", "range")
GPU_LEVEL_LABELS = {"auto": "Automatic", "low": "Lowest clocks", "high": "Highest clocks",
                    "range": "Clock range"}
GPU_LEVEL_FILE = "power_dpm_force_performance_level"
GPU_OD_FILE = "pp_od_clk_voltage"
GPU_CLOCK_STEP = 50


def gpu_device():
    """The amdgpu device directory in sysfs, or None."""
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        dev = card / "device"
        try:
            if (dev / "vendor").read_text().strip() == "0x1002" and (dev / GPU_LEVEL_FILE).exists():
                return dev
        except OSError:
            continue
    return None


def gpu_od():
    """((current min, current max), (lowest, highest allowed)) GPU clock in MHz from
    the driver's overdrive table, or None without overdrive."""
    dev = gpu_device()
    try:
        text = (dev / GPU_OD_FILE).read_text()
    except (TypeError, OSError):
        return None
    cur, allowed, section = {}, None, None
    for line in text.splitlines():
        s = line.strip()
        if s.endswith(":"):
            section = s[:-1]
            continue
        m = re.match(r"(\d+):\s*(\d+)\s*mhz", s, re.I)
        if section == "OD_SCLK" and m:
            cur[int(m[1])] = int(m[2])
        m = re.match(r"sclk:\s*(\d+)\s*mhz\s+(\d+)\s*mhz", s, re.I)
        if section == "OD_RANGE" and m:
            allowed = (int(m[1]), int(m[2]))
    if 0 not in cur or 1 not in cur or not allowed:
        return None
    return (cur[0], cur[1]), allowed


_od = gpu_od()
GPU_CLOCK_RANGE = _od[1] if _od else (600, 3000)


def gpu_supported() -> bool:
    return gpu_device() is not None


def gpu_writable() -> bool:
    """Can we change the level and the clock range (udev rule installed)?"""
    dev = gpu_device()
    return bool(dev) and all(os.access(dev / f, os.W_OK) for f in (GPU_LEVEL_FILE, GPU_OD_FILE)
                             if (dev / f).exists())


def gpu_level() -> str:
    """The driver's performance level now: auto, low, high, manual, profile_*."""
    try:
        return (gpu_device() / GPU_LEVEL_FILE).read_text().strip()
    except (TypeError, OSError):
        return "?"


def gpu_clock() -> int:
    """The GPU clock now, in MHz (0 if unknown)."""
    dev = gpu_device()
    for f in (dev.glob("hwmon/hwmon*/freq1_input") if dev else ()):
        try:
            return int(f.read_text()) // 1_000_000
        except (OSError, ValueError):
            pass
    return 0


def gpu_state() -> str:
    """Short description of the GPU setting in force, e.g. 'auto' or 'range 600-1500 MHz'."""
    level, od = gpu_level(), gpu_od()
    if level == "manual" and od:
        return f"range {od[0][0]}-{od[0][1]} MHz"
    return level


def _gpu_write(name, value):
    path = gpu_device() / name
    if DRY_RUN:
        print(f"[dry-run] {value} > {path}", file=sys.stderr)
        return
    try:
        path.write_text(value + "\n")
    except PermissionError:
        raise KbdLightError("no permission to change the GPU settings: install the udev rules "
                            "(system-install.sh or the package)") from None
    except OSError as e:
        raise KbdLightError(f"the graphics driver refused '{value}' for {name}: {e}") from None


def apply_gpu(t) -> list:
    """Bring the GPU to a mode's setting. Writes only what differs; returns what it did."""
    if not gpu_supported():
        return []
    want, level, od = t["gpu_level"], gpu_level(), gpu_od()
    if want == "range":
        lo, hi = t["gpu_min_clock"], t["gpu_max_clock"]
        if level == "manual" and od and od[0] == (lo, hi) and not DRY_RUN:
            return []
        if not od and not DRY_RUN:
            raise KbdLightError("the graphics driver has no overdrive table: GPU clock range unavailable")
        _gpu_write(GPU_LEVEL_FILE, "manual")  # the range can only be set in manual
        _gpu_write(GPU_OD_FILE, f"s 0 {lo}")
        _gpu_write(GPU_OD_FILE, f"s 1 {hi}")
        _gpu_write(GPU_OD_FILE, "c")
        return [f"GPU clock {lo}-{hi} MHz"]
    if level == want and not DRY_RUN:
        return []
    if level == "manual" and od:
        # Leaving a clock range: put the driver's own range back first.
        _gpu_write(GPU_OD_FILE, "r")
        _gpu_write(GPU_OD_FILE, "c")
    _gpu_write(GPU_LEVEL_FILE, want)
    return [f"GPU {want}"]


# --- Wi-Fi power saving -----------------------------------------------------
# 802.11 power save (iw's power_save), per battery mode. On AC it is always off.
# Only this one: PCIe power saving (ASPM) and Bluetooth autosuspend are what make
# the MT7925 drop out. NetworkManager sets its own default at every connection,
# so the service applies this again after each one.
WIFI_HELPER = "legion7a-wifi"


def wifi_interfaces() -> list:
    """Wi-Fi interfaces that are up (the same rule as the legion7a-wifi helper)."""
    found = []
    for d in sorted(Path("/sys/class/net").glob("*")):
        try:
            if (d / "phy80211").exists() and (d / "operstate").read_text().strip() == "up":
                found.append(d.name)
        except OSError:
            continue
    return found


def wifi_power_save():
    """True / False if Wi-Fi power saving is on / off, None if unknown or not connected.
    With several interfaces that disagree, None as well."""
    import subprocess
    states = set()
    for name in wifi_interfaces():
        try:
            r = subprocess.run([tool_path("iw"), "dev", name, "get", "power_save"],
                               capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return None
        m = re.search(r"Power save:\s*(on|off)", r.stdout)
        states.add(m[1] == "on" if m else None)
    return states.pop() if len(states) == 1 else None


def apply_wifi(mode=None) -> list:
    """Bring Wi-Fi power saving to the mode's battery setting, or off on AC.
    Writes only if it differs; returns what it did."""
    source = current_source()
    want = load_tuning(source)[mode or effective_mode()]["wifi_power_save"]
    if not wifi_interfaces() or wifi_power_save() == want:
        return []
    helper = root_helper(WIFI_HELPER)
    if helper is None:
        raise KbdLightError(f"{WIFI_HELPER} isn't installed, so Wi-Fi power saving can't be changed")
    _run_sudo([helper, "on" if want else "off"])
    return [f"Wi-Fi power saving {'on' if want else 'off'}"]


def default_tuning(mode):
    s, sl, f = FIRMWARE_LIMITS[mode]
    # Defaults reproduce what the legion-* tuned profiles used to set.
    fast = mode in ("performance", EXTREME)
    return {"enabled": False, "sustained": s, "slow": sl, "fast": f,
            "undervolt_enabled": False, "undervolt": 0, "temp_limit": TEMP_DEFAULT,
            "min_clock_enabled": fast, "min_clock": 1800,
            "max_clock_enabled": mode == "power-saver", "max_clock": 1800 if mode == "power-saver" else CLOCK_MAX_MHZ,
            "boost": fast, "wifi_power_save": False,
            "gpu_level": "auto", "gpu_min_clock": GPU_CLOCK_RANGE[0], "gpu_max_clock": GPU_CLOCK_RANGE[1]}


def enforce_ladder(t, key):
    """Keep sustained <= slow <= fast with `key` as set: limits below it are lowered
    to it if they're higher, limits above it raised to it if they're lower."""
    i = LIMIT_KEYS.index(key)
    v = t[key]
    for k in LIMIT_KEYS[:i]:
        t[k] = min(t[k], v)
    for k in LIMIT_KEYS[i + 1:]:
        t[k] = max(t[k], v)
    return t


def normalize_tuning(mode, t, source="ac"):
    out = default_tuning(mode)
    t = dict(t or {})
    if "undervolt" in t and "undervolt_enabled" not in t:
        # Older settings: the undervolt was switched by the firmware override.
        t["undervolt_enabled"] = bool(t.get("enabled")) and int(t["undervolt"]) != 0
    out.update(t)
    out["enabled"] = bool(out["enabled"])
    if mode in LIMITS_LOCKED:
        out["enabled"] = False  # the firmware won't hold limits in these modes
    for k in LIMIT_KEYS:
        lo, hi = limit_range(k, source, mode)
        out[k] = max(lo, min(hi, int(out[k])))
    # Keep the ladder sane: sustained <= slow <= fast.
    out["slow"] = max(out["slow"], out["sustained"])
    out["fast"] = max(out["fast"], out["slow"])
    out["undervolt"] = max(UNDERVOLT_MIN, min(0, int(out["undervolt"])))
    out["undervolt_enabled"] = bool(out["undervolt_enabled"])
    out["temp_limit"] = max(TEMP_RANGE[0], min(TEMP_RANGE[1], int(out["temp_limit"])))
    out["boost"] = bool(out["boost"])
    out["wifi_power_save"] = source == "battery" and bool(out["wifi_power_save"])  # never on AC
    for k in ("min_clock", "max_clock"):
        out[k + "_enabled"] = bool(out[k + "_enabled"])
        out[k] = max(CLOCK_MIN_MHZ, min(CLOCK_MAX_MHZ, int(out[k])))
    if out["min_clock_enabled"] and out["max_clock_enabled"]:
        out["max_clock"] = max(out["max_clock"], out["min_clock"])
    if out["gpu_level"] not in GPU_LEVELS:
        out["gpu_level"] = "auto"
    glo, ghi = GPU_CLOCK_RANGE
    for k in ("gpu_min_clock", "gpu_max_clock"):
        v = max(glo, min(ghi, int(out[k])))
        out[k] = glo + round((v - glo) / GPU_CLOCK_STEP) * GPU_CLOCK_STEP if v not in (glo, ghi) else v
    out["gpu_max_clock"] = max(out["gpu_max_clock"], out["gpu_min_clock"])
    return out


# Tuning is kept separately for AC and battery. On battery the EC only offers
# power saver and balanced, so that's all the battery set has.
SOURCES = ("ac", "battery")
SOURCE_LABELS = {"ac": "AC power", "battery": "Battery"}
SOURCE_MODES = {"ac": TUNING_MODES, "battery": ("power-saver", "balanced")}
SPECIAL_MODES = (EXTREME,)


def current_source() -> str:
    return "ac" if on_ac_power() else "battery"


def _raw_tuning():
    try:
        raw = json.loads(CONFIG_FILE.read_text()).get("tuning", {})
    except (FileNotFoundError, ValueError, OSError):
        raw = {}
    if raw and not any(k in raw for k in SOURCES):
        # Older config: one set for both. It becomes AC's, and battery starts as a copy.
        raw = {"ac": raw, "battery": {m: raw[m] for m in SOURCE_MODES["battery"] if m in raw}}
    return raw


def load_tuning(source=None):
    """Per-mode tuning for a power source (default: the current one).
    Always has every mode; modes a source can't use just hold defaults."""
    source = source or current_source()
    raw = _raw_tuning().get(source, {})
    return {m: normalize_tuning(m, raw.get(m), source) for m in TUNING_MODES}


def save_tuning(tuning, source=None):
    """Save one source's tuning (dict of mode -> settings); the other source is kept."""
    source = source or current_source()
    try:
        data = json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        data = load_config()
    raw = _raw_tuning()
    all_sets = {src: {m: normalize_tuning(m, raw.get(src, {}).get(m), src) for m in SOURCE_MODES[src]}
                for src in SOURCES}
    all_sets[source] = {m: normalize_tuning(m, tuning.get(m), source) for m in SOURCE_MODES[source]}
    data["tuning"] = all_sets
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


def effective_mode() -> str:
    fw = lenovo_profile()
    for mode, name in SPECIAL_FIRMWARE.items():
        if fw == name:
            return mode
    return get_power_mode()


def _co_value(steps: int) -> int:
    # ryzenadj takes negative Curve Optimizer counts as 0x100000 - |steps|.
    return steps if steps >= 0 else 0x100000 + steps


# The Curve Optimizer value can't be read back, so the last one sent is recorded
# here. /dev/shm is cleared on reboot, when the CPU is back to 0 as well.
CO_RECORD = Path("/dev/shm/legion7a-coall")


def sent_undervolt():
    """Last undervolt sent (0 after a reboot), or None if unknown (e.g. after resume)."""
    try:
        v = CO_RECORD.read_text().strip()
    except OSError:
        return 0
    try:
        return int(v)
    except ValueError:
        return None


def forget_undervolt():
    """Mark the CPU's undervolt as unknown, so the next apply sends it again."""
    if not DRY_RUN:
        try:
            CO_RECORD.write_text("unknown")
        except OSError:
            pass


# Power limits we sent and that may still be in force ("s,sl,f"); cleared once the
# firmware's own limits are put back. Also on /dev/shm, so a reboot clears it.
LIMITS_RECORD = Path("/dev/shm/legion7a-limits")
# Firmware limits seen right after each mode switch (before our tuning lands), so
# the real per-source values replace the AC table above once they've been seen.
FW_LIMITS_CACHE = CONFIG_DIR / "firmware_limits.json"


def firmware_limits(mode, source="ac"):
    try:
        v = json.loads(FW_LIMITS_CACHE.read_text())[source][mode]
        return tuple(int(x) for x in v)
    except (OSError, ValueError, KeyError, TypeError):
        return FIRMWARE_LIMITS[mode]


def remember_firmware_limits(mode, source, limits):
    if not limits or DRY_RUN:
        return
    try:
        if tuple(int(x) for x in LIMITS_RECORD.read_text().split(",")) == tuple(limits):
            return  # still our own limits (the firmware didn't reset them)
    except (OSError, ValueError):
        pass
    try:
        data = json.loads(FW_LIMITS_CACHE.read_text())
    except (OSError, ValueError):
        data = {}
    data.setdefault(source, {})[mode] = list(limits)
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        FW_LIMITS_CACHE.write_text(json.dumps(data, indent=2) + "\n")
    except OSError:
        pass


def limits_sent() -> bool:
    return LIMITS_RECORD.exists()


def test_undervolt(steps: int) -> str:
    """Send an undervolt now without saving it (the app's test). The saved one comes
    back with the next mode change, and a restart starts from 0, so a value that
    crashes the laptop is never applied at boot."""
    steps = max(UNDERVOLT_MIN, min(0, int(steps)))
    if sent_undervolt() == steps and not DRY_RUN:
        return ""
    _run_sudo(["ryzenadj", f"--set-coall={_co_value(steps)}"])
    if not DRY_RUN:
        CO_RECORD.write_text(str(steps))
    return f"undervolt {steps} (testing, not saved)"


def undervolt_target(t) -> int:
    """The Curve Optimizer count a mode wants: its own switch, independent of the limits."""
    return t["undervolt"] if t["undervolt_enabled"] else 0


def tuning_command(mode, tuning=None, only_changed=False, source=None):
    """ryzenadj arguments for a mode, or None if there's nothing to send.

    With only_changed, limits already in force and an undervolt already sent are
    left out: every ryzenadj message talks to the chip's SMU without coordinating
    with the graphics driver, so the fewer the better."""
    tuning = tuning or load_tuning()
    t = tuning[mode]
    args = []
    target = None
    # Temperature limit: Extreme's own; every other mode gets the firmware's 100 C
    # back if Extreme's is still in force.
    temp = t["temp_limit"] if mode == EXTREME else TEMP_DEFAULT
    live_temp = live_temp_limit()
    if (live_temp is not None and live_temp != temp) or (mode == EXTREME and temp != TEMP_DEFAULT
                                                         and not only_changed):
        args.append(f"--tctl-temp={temp}")
    if t["enabled"]:
        target = tuple(t[k] for k in LIMIT_KEYS)
    elif limits_sent() and mode not in LIMITS_LOCKED:
        # Override turned off: put the firmware's own limits for this mode back
        # instead of leaving the last ones we sent in force.
        target = firmware_limits(mode, source or current_source())
    if target:
        live = live_limits() if only_changed else None
        for i, k in enumerate(LIMIT_KEYS):
            if live and live[i] == target[i]:
                continue
            args.append(f"{RYZENADJ_FLAGS[k]}={target[i] * 1000}")
    # The undervolt persists until changed, so modes without one send 0 to undo
    # a previous mode's.
    uv = undervolt_target(t)
    if not only_changed or sent_undervolt() != uv:
        args.append(f"--set-coall={_co_value(uv)}")
    return args or None


def clock_targets(mode, tuning=None):
    """(min MHz, max MHz, boost) for a mode; disabled limits fall back to the hardware range."""
    t = (tuning or load_tuning())[mode]
    lo = t["min_clock"] if t["min_clock_enabled"] else CLOCK_MIN_MHZ
    hi = t["max_clock"] if t["max_clock_enabled"] else CLOCK_MAX_MHZ
    return lo, max(lo, hi), t["boost"]


def current_min_clock() -> int:
    return _cpuinfo_mhz("scaling_min_freq", CLOCK_MIN_MHZ)


def current_max_clock() -> int:
    return _cpuinfo_mhz("scaling_max_freq", CLOCK_MAX_MHZ)


def current_boost() -> bool:
    try:
        return Path("/sys/devices/system/cpu/cpu0/cpufreq/boost").read_text().strip() == "1"
    except OSError:
        return True


TOOL_DIRS = ("/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin")


def tool_path(name) -> str:
    """Absolute path of a helper tool. sudo only searches its own secure_path,
    which on some distros leaves out /usr/local/bin (where a source-built
    ryzenadj goes), and the sudoers rule names absolute paths anyway."""
    for d in TOOL_DIRS:
        p = os.path.join(d, name)
        if os.access(p, os.X_OK):
            return p
    import shutil
    return shutil.which(name) or name


def _run_sudo(cmd):
    import subprocess

    cmd = [tool_path(cmd[0]), *cmd[1:]]
    name = os.path.basename(cmd[0])
    if DRY_RUN:
        print("[dry-run] sudo -n " + " ".join(cmd), file=sys.stderr)
        return
    try:
        r = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        if name == "ryzenadj":
            forget_undervolt()
        raise KbdLightError(f"{name} did not respond within 15 s") from None
    if r.returncode != 0:
        raise KbdLightError(f"{name} failed: {(r.stderr or r.stdout).strip()}")


def apply_tuning(mode=None, resend=False) -> str:
    """Apply the current power source's tuning for `mode` (default: the active one).
    Only what differs is sent, unless `resend`: then the limits and the undervolt go
    out even if the chip reports them (it can report the old ones after suspend).
    Returns a short summary."""
    mode = mode or effective_mode()
    source = current_source()
    tuning = load_tuning(source)
    done = []
    args = tuning_command(mode, tuning, only_changed=not resend, source=source)
    if args:
        _run_sudo(["ryzenadj", *args])
        done.append(" ".join(args))
        uv = next((a for a in args if a.startswith("--set-coall=")), None)
        if uv and not DRY_RUN:
            t = tuning[mode]
            CO_RECORD.write_text(str(undervolt_target(t)))
    t = tuning[mode]
    if not DRY_RUN:
        if t["enabled"]:
            LIMITS_RECORD.write_text(",".join(str(t[k]) for k in LIMIT_KEYS))
        elif limits_sent():
            LIMITS_RECORD.unlink(missing_ok=True)
            if mode not in LIMITS_LOCKED:
                done.append("firmware limits restored")
    # CPU clock: boost, then max, then min (so min never ends up above max).
    # Disabled limits go back to the hardware range so a previous mode's limit
    # doesn't linger. Each is only written when it differs from what's in force.
    lo, hi, boost = clock_targets(mode, tuning)
    if current_boost() != boost or DRY_RUN:
        _run_sudo(["cpupower", "set", "--boost", "1" if boost else "0"])
        done.append(f"boost {'on' if boost else 'off'}")
    # With boost off the kernel caps the max at the base clock: compare against that.
    if abs(current_max_clock() - min(hi, _cpuinfo_mhz("cpuinfo_max_freq", hi))) > 1 or DRY_RUN:
        if current_min_clock() > hi:
            _run_sudo(["cpupower", "frequency-set", "-d", f"{lo}MHz"])
        _run_sudo(["cpupower", "frequency-set", "-u", f"{hi}MHz"])
        done.append(f"max clock {hi} MHz")
    if abs(current_min_clock() - lo) > 1 or DRY_RUN:
        _run_sudo(["cpupower", "frequency-set", "-d", f"{lo}MHz"])
        done.append(f"min clock {lo} MHz")
    try:
        done += apply_wifi(mode)
    except KbdLightError as e:
        done.append(str(e))  # minor: doesn't hold up the rest
    done += apply_gpu(t)  # last: a missing udev rule here doesn't hold up the rest
    return f"{mode} on {source}: " + ("; ".join(done) if done else "already in force")


def live_limits():
    """(sustained, slow, fast) watts currently enforced by the SMU, or None."""
    try:
        b = Path("/sys/kernel/ryzen_smu_drv/pm_table").read_bytes()
        f = struct.unpack_from("<6f", b)
        return round(f[0]), round(f[4]), round(f[2])
    except (OSError, struct.error):
        return None


# ---------------------------------------------------------------- firmware follows power mode
# tuned's [acpi] plugin is disabled in the legion-* profiles because on every
# profile switch it first restored "balanced" and then wrote the new mode; the
# Fn+Q light sometimes missed the second write. kbdlightd writes the mode here
# instead: once per handler, and only when it differs.

POWER_MODE_TO_FIRMWARE = {"power-saver": "low-power", "balanced": "balanced", "performance": "performance"}


def platform_profile_handlers():
    """[(name, profile_path)] with the Lenovo handler last, so the light changes once, at the end."""
    out = []
    for d in sorted(Path("/sys/class/platform-profile").glob("platform-profile-*")):
        try:
            out.append(((d / "name").read_text().strip(), d / "profile"))
        except OSError:
            continue
    out.sort(key=lambda h: h[0] == "lenovo-wmi-gamezone")
    return out


def sync_firmware_to(mode: str):
    """Make every firmware handler match a power-profiles mode. Returns the writes made."""
    target = POWER_MODE_TO_FIRMWARE.get(mode)
    if not target:
        return []
    writes = []
    for name, path in platform_profile_handlers():
        try:
            current = path.read_text().strip()
            choices = (path.parent / "choices").read_text().split()
        except OSError:
            continue
        if current == target or target not in choices:
            continue
        if current in SPECIAL_FIRMWARE.values() and target == "performance":
            continue  # Extreme sits on top of performance: leave it
        if DRY_RUN:
            print(f"[dry-run] {name}: {current} -> {target}", file=sys.stderr)
        else:
            try:
                path.write_text(target)
            except OSError as e:
                raise KbdLightError(f"could not set {name} to {target}: {e}") from None
        writes.append(f"{name} {current}->{target}")
    return writes


def select_mode(mode: str):
    """User picked a mode (app / CLI). Unlike set_power_mode this also leaves Extreme:
    Extreme -> Performance doesn't change powerprofilesctl (both are "performance"),
    so nothing else would touch the firmware."""
    if mode in SPECIAL_MODES:
        return set_special(mode)
    set_power_mode(mode)
    fw = lenovo_profile()
    if mode == "performance" and fw in SPECIAL_FIRMWARE.values():
        if DRY_RUN:
            print(f"[dry-run] lenovo-wmi-gamezone: {fw} -> performance", file=sys.stderr)
            return
        try:
            lenovo_profile_path().write_text("performance")
        except OSError as e:
            raise KbdLightError(f"could not leave {fw}: {e}") from None


# --- Fan curves (one per power mode) ----------------------------------------
# The laptop has two fans. The kernel's lenovo_wmi_other driver offers only the
# left one (fan 1) as hwmon: fan1_target takes an RPM (0 = firmware control),
# within fan1_min..fan1_max in steps of fan1_div. The firmware's capability list
# marks the right fan (fan 2) unsupported, but its WMI method sets and reads it
# like fan 1; the root helper legion7a-fan does that through acpi_call. Setting
# one fan alone is worse than none: in Extreme the firmware then runs the other
# at full speed. So the service drives both fans from a 4-point curve while a
# mode with its curve turned on is active, and hands both back (0) whenever it
# stops. Without the helper the curves stay off.

FAN_HWMON_NAME = "lenovo_wmi_other"
FAN_MODES = TUNING_MODES
FAN_HELPER = "legion7a-fan"           # root helper for the right fan (fan 2)
FAN_POINTS = 4
FAN_TEMP_RANGE = (30, 100)
FAN_RPM_FALLBACK = (1700, 5700, 100)  # measured min / max / step, if the driver can't say
FAN_POLL_MS = 1000                    # how often the service reads the temperature
FAN_SMOOTH_RANGE = (1, 10)            # seconds of readings the curve averages (1 = latest only)
FAN_STUCK_MARGIN = 800                # RPM above the target that counts as not obeyed
FAN_STUCK_S = 30                      # ... for this many seconds: the service asks again
# The default curve follows the firmware's own fan table (LENOVO_FAN_TABLE_DATA,
# the starting point of Lenovo's Custom curve): 10 steps of 1900-6500 RPM, by
# CPU temperature (35-60 °C, steps 1-6) or the GPU sensor (52-74 °C, steps 1-10).
# CPU and GPU share one die and Tctl, so the higher step of the two, in 4 points,
# capped at the 5700 RPM the fans accept.
DEFAULT_FAN = {"enabled": False, "smooth": 5,
               "points": [[44, 2300], [62, 3200], [70, 4900], [74, 5700]]}


def _hwmon(name):
    for h in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            if (h / "name").read_text().strip() == name:
                return h
        except OSError:
            continue
    return None


def fan_hwmon():
    h = _hwmon(FAN_HWMON_NAME)
    return h if h and (h / "fan1_target").exists() else None


def _read_int(path, fallback=None):
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return fallback


def fan_range():
    """(min, max, step) RPM the fan accepts."""
    h = fan_hwmon()
    lo, hi, step = FAN_RPM_FALLBACK
    if not h:
        return lo, hi, step
    return (_read_int(h / "fan1_min", lo), _read_int(h / "fan1_max", hi),
            _read_int(h / "fan1_div", step) or step)


def fan_speed():
    h = fan_hwmon()
    return _read_int(h / "fan1_input") if h else None


def fan_target():
    h = fan_hwmon()
    return _read_int(h / "fan1_target") if h else None


def fan_supported() -> bool:
    return fan_hwmon() is not None


def fan_writable() -> bool:
    h = fan_hwmon()
    return bool(h) and os.access(h / "fan1_target", os.W_OK)


def fan2_helper():
    """The right fan's root helper (legion7a-fan), or None if it isn't installed."""
    return root_helper(FAN_HELPER)


def fan2_speed():
    """The right fan's RPM, read through the root helper, or None."""
    import subprocess
    helper = fan2_helper()
    if not helper:
        return None
    try:
        r = subprocess.run(["sudo", "-n", helper, "get", "2"], capture_output=True, text=True, timeout=10)
        return int(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class FanHelper:
    """legion7a-fan kept running in its "serve" mode for the service, so all its
    right-fan writes and reads take one sudo instead of one each."""

    def __init__(self):
        self.proc = None

    def open(self):
        import subprocess
        if self.proc is not None:
            return
        helper = fan2_helper()
        if helper is None:
            raise KbdLightError(f"{FAN_HELPER} isn't installed, so the right fan can't be set")
        if DRY_RUN:
            print(f"[dry-run] sudo -n {helper} serve", file=sys.stderr)
            return
        self.proc = subprocess.Popen(["sudo", "-n", helper, "serve"], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     bufsize=1)
        first = self.proc.stdout.readline().strip()
        if first != "ok ready":
            err = first.removeprefix("error ").strip() or self.proc.stderr.read().strip()
            self.close()
            if "password" in err:
                err = f"sudo needs the legion7a sudoers rule for {FAN_HELPER}"
            raise KbdLightError(f"right fan: {err or 'helper did not start'}")

    def _ask(self, line, retry=True) -> int:
        if DRY_RUN:
            print(f"[dry-run] {FAN_HELPER}: {line}", file=sys.stderr)
            return 0
        if self.proc is None:
            raise KbdLightError("right fan: helper not running")
        try:
            self.proc.stdin.write(line + "\n")
            reply = self.proc.stdout.readline().strip()
        except OSError:
            reply = ""
        if not reply:  # the helper went away: start it again, once
            self.close()
            if retry:
                self.open()
                return self._ask(line, retry=False)
            raise KbdLightError("right fan: helper stopped")
        if not reply.startswith("ok "):
            raise KbdLightError(f"right fan: {reply.removeprefix('error ')}")
        return int(reply[3:])

    def set(self, rpm: int) -> int:
        return self._ask(f"set 2 {int(rpm)}")

    def get(self) -> int:
        return self._ask("get 2")

    def close(self):
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 - it's going either way
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None


def set_fan_target(rpm: int):
    """Set fan1 to a fixed RPM (snapped to the fan's range and step), or 0 = firmware."""
    h = fan_hwmon()
    if not h:
        raise KbdLightError("no Lenovo fan control (lenovo_wmi_other hwmon) found")
    rpm = int(rpm)
    if rpm:
        lo, hi, step = fan_range()
        rpm = max(lo, min(hi, round(rpm / step) * step))
    if DRY_RUN:
        print(f"[dry-run] fan1_target = {rpm}", file=sys.stderr)
        return rpm
    try:
        (h / "fan1_target").write_text(f"{rpm}\n")
    except OSError as e:
        raise KbdLightError(f"could not set the fan speed: {e}") from e
    return rpm


def cpu_temp():
    """Tctl from k10temp in °C (the APU's hottest point; CPU and GPU share it)."""
    h = _hwmon("k10temp")
    v = _read_int(h / "temp1_input") if h else None
    return None if v is None else v / 1000


def normalize_fan(f):
    lo_t, hi_t = FAN_TEMP_RANGE
    lo_r, hi_r, step = fan_range()
    out = json.loads(json.dumps(DEFAULT_FAN))
    if isinstance(f, dict):
        out["enabled"] = bool(f.get("enabled", out["enabled"]))
        try:
            if "smooth" in f:
                s = int(f["smooth"])
            elif "ramp" in f:  # older setting: ramp 1-100 becomes the nearest 1-10 s
                s = round(1 + (int(f["ramp"]) - 1) / 99 * 9)
            else:
                s = out["smooth"]
            out["smooth"] = max(FAN_SMOOTH_RANGE[0], min(FAN_SMOOTH_RANGE[1], s))
        except (TypeError, ValueError):
            pass
        pts = f.get("points")
        if isinstance(pts, list) and len(pts) == FAN_POINTS:
            try:
                out["points"] = [[int(t), int(r)] for t, r in pts]
            except (TypeError, ValueError):
                pass
    pts = sorted(out["points"])
    for i, (t, r) in enumerate(pts):
        # Temperatures strictly rising (1 °C apart), speeds never falling.
        t = max(lo_t + i, min(hi_t - (FAN_POINTS - 1 - i), t))
        if i:
            t = max(t, pts[i - 1][0] + 1)
        r = max(lo_r, min(hi_r, round(r / step) * step))
        if i:
            r = max(r, pts[i - 1][1])
        pts[i] = [t, r]
    out["points"] = pts
    return out


def fan_curve_ladder(points, index, key):
    """After point `index` changed (key 0 = temp, 1 = rpm), push the other points
    so temperatures keep rising and speeds never fall, like the power limits."""
    pts = [list(p) for p in points]
    v = pts[index][key]
    gap = 1 if key == 0 else 0
    for i in range(index + 1, len(pts)):
        pts[i][key] = max(pts[i][key], v + gap * (i - index))
    for i in range(index - 1, -1, -1):
        pts[i][key] = min(pts[i][key], v - gap * (index - i))
    return pts


def fan_curve_rpm(points, temp):
    """The curve's RPM at `temp`: flat before the first and after the last point,
    a straight line between points."""
    if temp <= points[0][0]:
        return points[0][1]
    for (t0, r0), (t1, r1) in zip(points, points[1:]):
        if temp <= t1:
            return r0 + (r1 - r0) * (temp - t0) / (t1 - t0)
    return points[-1][1]


def fan_smoothed_temp(readings, seconds, points):
    """The temperature the curve uses: the mean of the last `seconds` readings
    (one a second), so the split-second spikes the CPU sensor shows whenever a
    program starts barely move it. Safety: once the latest reading reaches the
    curve's top point, it is used as it is, so the fans never wait on the average
    when the CPU is that hot."""
    latest = readings[-1]
    if latest >= points[-1][0]:
        return latest
    window = readings[-seconds:]
    return sum(window) / len(window)


def load_fan(mode=EXTREME):
    try:
        raw = json.loads(CONFIG_FILE.read_text()).get("fan", {})
    except (FileNotFoundError, ValueError, OSError):
        raw = {}
    if mode == EXTREME and mode not in raw and len(raw) == 1:
        return normalize_fan(next(iter(raw.values())))  # older settings: the one curve saved
    return normalize_fan(raw.get(mode))


def save_fan(fan, mode=EXTREME):
    try:
        data = json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        data = load_config()
    data.setdefault("fan", {})[mode] = normalize_fan(fan)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


def notify_service_fan():
    """Tell kbdlightd a fan curve was saved, so it applies it at once."""
    import subprocess
    try:
        subprocess.run(["systemctl", "--user", "kill", "--kill-whom=main", "--signal=SIGUSR1", "kbdlightd.service"],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


# --- Battery charging and firmware switches ---------------------------------
# The battery's charge mode (Standard / Rapid charge / Conservation) and the
# ideapad driver's Fn lock and Always-on USB. The firmware keeps all of them
# across restarts. Writable by the admin group through 72-legion7a-settings.rules.
CHARGE_MODES = ("Standard", "Fast", "Long_Life")  # the kernel's names
CHARGE_LABELS = {"Standard": "Standard", "Fast": "Rapid charge", "Long_Life": "Conservation"}
CHARGE_NOTES = {
    "Standard": "Charges normally, to 100%.",
    "Fast": "Charges faster, but runs warmer and wears the battery a little faster over time.",
    "Long_Life": "Stops at about 80% to make the battery last longer. Best if the laptop is "
                 "mostly plugged in.",
}
IDEAPAD_SWITCHES = {"fn_lock": "Fn lock", "usb_charging": "Always-on USB", "camera_power": "Camera"}


def battery_dir():
    """The battery in sysfs (the one with a charge mode, if any), or None."""
    batteries = []
    for ps in sorted(Path("/sys/class/power_supply").iterdir()):
        try:
            if (ps / "type").read_text().strip() == "Battery":
                batteries.append(ps)
        except OSError:
            continue
    return next((b for b in batteries if (b / "charge_types").exists()), None) or \
        (batteries[0] if batteries else None)


def battery_status():
    """(percent, status) e.g. (69, 'Charging'), or None without a battery."""
    b = battery_dir()
    try:
        return int((b / "capacity").read_text()), (b / "status").read_text().strip()
    except (TypeError, OSError, ValueError):
        return None


def charge_modes():
    """(available kernel names, current one), or None if the battery has no charge mode."""
    b = battery_dir()
    try:
        words = (b / "charge_types").read_text().split()
    except (TypeError, OSError):
        return None
    current = next((w[1:-1] for w in words if w.startswith("[")), None)
    available = [w.strip("[]") for w in words]
    return [m for m in CHARGE_MODES if m in available], current


def charge_writable() -> bool:
    b = battery_dir()
    return bool(b) and os.access(b / "charge_types", os.W_OK)


def set_charge_mode(mode):
    modes = charge_modes()
    if not modes or mode not in modes[0]:
        raise KbdLightError(f"charge mode {mode} isn't available here")
    if DRY_RUN:
        print(f"[dry-run] charge_types -> {mode}", file=sys.stderr)
        return
    try:
        (battery_dir() / "charge_types").write_text(mode)
    except PermissionError:
        raise KbdLightError("no permission to change the charge mode: install the udev rules "
                            "(system-install.sh or the package)") from None
    except OSError as e:
        raise KbdLightError(f"could not set the charge mode: {e}") from None


def battery_health():
    """Wear facts about the battery, or None: cycles, full and design capacity (Wh), maker."""
    b = battery_dir()
    if b is None:
        return None

    def read(name):
        try:
            return (b / name).read_text().strip()
        except OSError:
            return ""

    full, design = read("energy_full"), read("energy_full_design")
    unit = 1e6  # µWh -> Wh
    if not (full.isdigit() and design.isdigit()):  # some batteries report charge (µAh) instead
        full, design, unit = read("charge_full"), read("charge_full_design"), None
    h = {"cycles": int(read("cycle_count")) if read("cycle_count").isdigit() else None,
         "maker": " ".join(x for x in (read("manufacturer"), read("model_name")) if x),
         "technology": read("technology"), "full": None, "design": None, "unit": "Wh" if unit else "mAh"}
    if full.isdigit() and design.isdigit() and int(design) > 0:
        div = unit or 1000
        h["full"], h["design"] = int(full) / div, int(design) / div
    return h


def firmware_info() -> dict:
    """Model and firmware versions from the DMI table."""
    def dmi(name):
        try:
            return Path("/sys/class/dmi/id", name).read_text().strip()
        except OSError:
            return ""
    return {"model": dmi("product_version"), "machine": dmi("product_name"), "bios": dmi("bios_version"),
            "bios_release": dmi("bios_release"), "bios_date": dmi("bios_date"), "ec": dmi("ec_firmware_release")}


def _ideapad_file(name):
    for d in Path("/sys/bus/platform/drivers/ideapad_acpi").glob("VPC2004*"):
        if (d / name).exists():
            return d / name
    return None


def ideapad_switch(name):
    """True / False for an ideapad switch (fn_lock, usb_charging, camera_power), None if absent."""
    p = _ideapad_file(name)
    try:
        return p.read_text().strip() == "1"
    except (AttributeError, OSError):
        return None


def ideapad_writable(name) -> bool:
    p = _ideapad_file(name)
    return bool(p) and os.access(p, os.W_OK)


def set_ideapad_switch(name, on):
    p = _ideapad_file(name)
    if not p:
        raise KbdLightError(f"{IDEAPAD_SWITCHES.get(name, name)} isn't available here")
    if DRY_RUN:
        print(f"[dry-run] {name} -> {int(on)}", file=sys.stderr)
        return
    try:
        p.write_text("1" if on else "0")
    except PermissionError:
        raise KbdLightError(f"no permission to change {IDEAPAD_SWITCHES.get(name, name)}: install "
                            "the udev rules (system-install.sh or the package)") from None
    except OSError as e:
        raise KbdLightError(f"could not set {IDEAPAD_SWITCHES.get(name, name)}: {e}") from None


def reboot_to_firmware():
    """Restart now, straight into the BIOS setup screen."""
    import subprocess
    if DRY_RUN:
        print("[dry-run] systemctl reboot --firmware-setup", file=sys.stderr)
        return
    r = subprocess.run(["systemctl", "reboot", "--firmware-setup"], capture_output=True, text=True)
    if r.returncode != 0:
        raise KbdLightError((r.stderr or r.stdout).strip() or "could not restart into the BIOS setup")


WINDOWS_ENTRY = re.compile(r"^Boot([0-9A-Fa-f]{4})\*?\s+Windows Boot Manager\s+"
                           r"HD\(\d+,GPT,([0-9A-Fa-f-]{36}),[^)]*\)/\\EFI\\Microsoft\\Boot\\bootmgfw\.efi",
                           re.IGNORECASE)


def windows_boot_entry():
    """The firmware's Windows Boot Manager entry (e.g. "0001") if this is a UEFI
    system with one whose boot partition still exists, else None. Same test as
    legion7a-bootnext, which does the switching as root."""
    import shutil
    import subprocess
    tool = shutil.which("efibootmgr") or next(
        (p for p in ("/usr/bin/efibootmgr", "/usr/sbin/efibootmgr") if os.access(p, os.X_OK)), None)
    if tool is None or not os.path.isdir("/sys/firmware/efi"):
        return None
    try:
        out = subprocess.run([tool, "-v"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        m = WINDOWS_ENTRY.match(line)
        if m and os.path.exists(f"/dev/disk/by-partuuid/{m.group(2).lower()}"):
            return m.group(1)
    return None


def reboot_to_windows():
    """Restart now, straight into Windows (this start only: UEFI BootNext)."""
    import subprocess
    helper = root_helper("legion7a-bootnext")
    if helper is None:
        raise KbdLightError("legion7a-bootnext isn't installed (the package or system-install.sh installs it)")
    if DRY_RUN:
        print(f"[dry-run] sudo -n {helper}; systemctl reboot", file=sys.stderr)
        return
    r = subprocess.run(["sudo", "-n", helper], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        if "password" in msg:
            msg = "sudo needs the legion7a sudoers rule for legion7a-bootnext"
        raise KbdLightError(msg or "could not set Windows as the next start")
    r = subprocess.run(["systemctl", "reboot"], capture_output=True, text=True)
    if r.returncode != 0:
        raise KbdLightError((r.stderr or r.stdout).strip() or "could not restart")


def firmware_setup_supported() -> bool:
    """Can systemd restart straight into the BIOS setup on this machine?"""
    import subprocess
    try:
        r = subprocess.run(["busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                            "org.freedesktop.login1.Manager", "CanRebootToFirmwareSetup"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and '"yes"' in r.stdout


# ---------------------------------------------------------------- display, per power source
# kbdlightd applies these a few seconds after a plug / unplug and at login:
# refresh rate, adaptive sync, HDR (with wide colour) and backlight power saving
# through kscreen-doctor, and the sched_ext scheduler's mode through scxctl.
# Brightness and the power profile stay KDE's own energy settings (powerdevilrc):
# the app reads and writes them there, KDE applies them. None means "don't change".

VRR_POLICIES = ("never", "always", "automatic")  # kscreen's order: 0, 1, 2
VRR_LABELS = {"never": "Never", "always": "Always", "automatic": "Automatic"}
ABM_LEVELS = (0, 1, 2, 3, 4)
SCX_MODES = ("auto", "gaming", "powersave", "lowlatency", "server")
SCX_LABELS = {"auto": "Auto", "gaming": "Gaming", "powersave": "Power save",
              "lowlatency": "Low latency", "server": "Server"}
SCX_DEFAULTS = "defaults"  # scx_state's mode when the scheduler runs with its own defaults
SCX_LABELS[SCX_DEFAULTS] = "own defaults"
DISPLAY_KEYS = ("refresh", "vrr", "hdr", "abm", "scx_sched", "scx_mode")
DEFAULT_DISPLAY = {k: None for k in DISPLAY_KEYS}
KDE_GROUPS = {"ac": "AC", "battery": "Battery"}
DISPLAY_START_DELAY_MS = 10000  # at login: let KWin and KDE's own energy settings settle
DISPLAY_SWITCH_DELAY_MS = 3000  # after a plug / unplug


def normalize_display(raw) -> dict:
    d = dict(DEFAULT_DISPLAY)
    if not isinstance(raw, dict):
        return d
    r = raw.get("refresh")
    if isinstance(r, (int, float)) and 20 <= r <= 500:
        d["refresh"] = round(float(r), 2)
    if raw.get("vrr") in VRR_POLICIES:
        d["vrr"] = raw["vrr"]
    if isinstance(raw.get("hdr"), bool):
        d["hdr"] = raw["hdr"]
    if raw.get("abm") in ABM_LEVELS and not isinstance(raw.get("abm"), bool):
        d["abm"] = raw["abm"]
    if isinstance(raw.get("scx_sched"), str) and re.fullmatch(r"[a-z0-9_]+", raw["scx_sched"]):
        d["scx_sched"] = raw["scx_sched"]
    if raw.get("scx_mode") in SCX_MODES:
        d["scx_mode"] = raw["scx_mode"]
    return d


def load_display(source) -> dict:
    try:
        raw = json.loads(CONFIG_FILE.read_text()).get("display", {})
    except (FileNotFoundError, ValueError, OSError):
        raw = {}
    return normalize_display(raw.get(source))


def save_display(source, d):
    try:
        data = json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        data = load_config()
    data.setdefault("display", {})[source] = normalize_display(d)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


def notify_service_display():
    """Tell kbdlightd display settings were saved, so it applies them at once."""
    import subprocess
    try:
        subprocess.run(["systemctl", "--user", "kill", "--kill-whom=main", "--signal=SIGUSR2", "kbdlightd.service"],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def _run(cmd, timeout=10):
    import subprocess
    # Tools like kscreen-doctor are Qt apps too: don't hand them a caller's Qt platform
    # override (an offscreen render would make them miss the real session).
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        raise KbdLightError(f"{cmd[0]} isn't installed") from None
    except subprocess.TimeoutExpired:
        raise KbdLightError(f"{cmd[0]} did not respond within {timeout} s") from None


def panel_state():
    """The built-in screen as KDE sees it, or None (no KDE session / kscreen-doctor)."""
    try:
        r = _run(["kscreen-doctor", "-j"])
        outputs = json.loads(r.stdout).get("outputs", []) if r.returncode == 0 else []
    except (KbdLightError, ValueError):
        return None
    out = next((o for o in outputs if o.get("connected") and o.get("enabled")
                and (str(o.get("name", "")).startswith("eDP") or o.get("type") == 7)), None)
    if not out:
        return None
    modes = out.get("modes", [])
    cur = next((m for m in modes if str(m.get("id")) == str(out.get("currentModeId"))), None)
    size = cur["size"] if cur else out.get("size", {})
    same = [m for m in modes if m.get("size") == size]
    rates = sorted({round(float(m["refreshRate"]), 2) for m in same}, reverse=True)
    vrr = out.get("vrrPolicy")
    st = {
        "name": out["name"],
        "size": (size.get("width"), size.get("height")),
        "modes": same,
        "rates": rates,
        "refresh": round(float(cur["refreshRate"]), 2) if cur else None,
        "vrr": VRR_POLICIES[vrr] if isinstance(vrr, int) and 0 <= vrr < 3 else None,
        "hdr": bool(out.get("hdr")),
        "wcg": bool(out.get("wcg")),
        "brightness": round(out["brightness"] * 100) if isinstance(out.get("brightness"), (int, float)) else None,
        "abm": None,
    }
    try:  # backlight power saving isn't in the JSON, only in the text listing
        txt = re.sub(r"\x1b\[[0-9;]*m", "", _run(["kscreen-doctor", "-o"]).stdout)
        block = txt.split(f" {st['name']} ", 1)[1] if f" {st['name']} " in txt else txt
        m = re.search(r"Adaptive backlight modulation: supported, set to (\d+)", block)
        st["abm"] = int(m.group(1)) if m else None
    except KbdLightError:
        pass
    return st


def scx_state():
    """(scheduler, mode) of the running sched_ext scheduler, e.g. ("bpfland", "auto"), or None."""
    try:
        r = _run(["scxctl", "get"], timeout=5)
    except KbdLightError:
        return None
    m = re.search(r"running (\S+) in (\S+) mode", r.stdout)
    if m:
        return (m.group(1).lower(), m.group(2).lower())
    # a mode the scheduler has no settings for: scxctl says "running EEVDF with its own defaults"
    m = re.search(r"running (\S+) with its own defaults", r.stdout)
    return (m.group(1).lower(), SCX_DEFAULTS) if m else None


def scx_configured_modes(sched) -> list:
    """The modes scx_loader has settings for, e.g. ["auto"]; others run with the scheduler's defaults."""
    try:
        r = _run(["scxctl", "modes", "--sched", sched], timeout=5)
    except KbdLightError:
        return []
    m = re.search(r"\[(.*)\]", r.stdout)
    return [x.strip().lower() for x in m.group(1).split(",") if x.strip()] if m else []


def scx_schedulers() -> list:
    """The sched_ext schedulers scxctl can run, e.g. ["bpfland", "lavd", ...]."""
    try:
        r = _run(["scxctl", "list"], timeout=5)
    except KbdLightError:
        return []
    m = re.search(r"\[(.*)\]", r.stdout)
    return re.findall(r'"([a-z0-9_]+)"', m.group(1)) if m else []


def kde_power_settings(source) -> dict:
    """KDE's energy settings for `source`: brightness (%, None = KDE leaves it) and
    power profile (None = KDE leaves it)."""
    group = KDE_GROUPS[source]

    def read(sub, key):
        try:
            r = _run(["kreadconfig6", "--file", "powerdevilrc", "--group", group, "--group", sub,
                      "--key", key], timeout=5)
        except KbdLightError:
            return ""
        return r.stdout.strip()

    use = read("Display", "UseProfileSpecificDisplayBrightness").lower() == "true"
    b = read("Display", "DisplayBrightness")
    profile = read("Performance", "PowerProfile")
    return {"brightness": int(b) if use and b.isdigit() else None,
            "profile": profile if profile in POWER_MODES else None}


def set_kde_power_settings(source, brightness, profile):
    """Write KDE's energy settings for `source` and have KDE reload them."""
    group = KDE_GROUPS[source]
    if DRY_RUN:
        print(f"[dry-run] powerdevilrc {group}: brightness {brightness}, profile {profile}", file=sys.stderr)
        return

    def write(sub, key, value):
        cmd = ["kwriteconfig6", "--file", "powerdevilrc", "--group", group, "--group", sub, "--key", key]
        r = _run(cmd + (["--delete"] if value is None else [str(value)]), timeout=5)
        if r.returncode != 0:
            raise KbdLightError(f"couldn't write KDE's energy settings: {r.stderr.strip()}")

    write("Display", "UseProfileSpecificDisplayBrightness", "true" if brightness is not None else "false")
    if brightness is not None:
        write("Display", "DisplayBrightness", int(brightness))
    write("Performance", "PowerProfile", profile)
    try:
        _run(["busctl", "--user", "call", "org.kde.Solid.PowerManagement", "/org/kde/Solid/PowerManagement",
              "org.kde.Solid.PowerManagement", "reparseConfiguration"], timeout=5)
    except KbdLightError:
        pass  # KDE picks the file up at the next login anyway


def display_command(d, st):
    """kscreen-doctor arguments that bring the screen state `st` to the settings `d`
    (only what differs)."""
    n = st["name"]
    args = []
    if d["refresh"] is not None and st["refresh"] is not None and abs(st["refresh"] - d["refresh"]) > 0.05:
        mode = min(st["modes"], key=lambda m: abs(float(m["refreshRate"]) - d["refresh"]), default=None)
        if mode:
            args.append(f"output.{n}.mode.{mode['id']}")
    if d["vrr"] is not None and st["vrr"] != d["vrr"]:
        args.append(f"output.{n}.vrrpolicy.{d['vrr']}")
    if d["hdr"] is not None and (st["hdr"] != d["hdr"] or st["wcg"] != d["hdr"]):
        on = "enable" if d["hdr"] else "disable"
        args += [f"output.{n}.hdr.{on}", f"output.{n}.wcg.{on}"]
    if d["abm"] is not None and st["abm"] != d["abm"]:
        args.append(f"output.{n}.abm.{d['abm']}")
    return args


def apply_display(source=None, brightness=False, profile=False) -> str:
    """Apply `source`'s display settings (default: the power source in use) and the
    scheduler mode. With brightness / profile, also apply KDE's brightness and power
    profile for it now (KDE itself does that on plug / unplug). Returns a summary."""
    source = source or current_source()
    d = load_display(source)
    done = []
    st = panel_state()
    if st is None:
        if any(d[k] is not None for k in ("refresh", "vrr", "hdr", "abm")) or brightness:
            done.append("screen skipped (no KDE session yet)")
    else:
        args = display_command(d, st)
        kde = kde_power_settings(source) if (brightness or profile) else {}
        if brightness and kde.get("brightness") is not None and st["brightness"] != kde["brightness"]:
            args.append(f"output.{st['name']}.brightness.{kde['brightness']}")
        if args:
            if DRY_RUN:
                print("[dry-run] kscreen-doctor " + " ".join(args), file=sys.stderr)
            else:
                r = _run(["kscreen-doctor", *args], timeout=15)
                if r.returncode != 0:
                    raise KbdLightError(f"kscreen-doctor failed: {(r.stderr or r.stdout).strip()}")
            done.append(" ".join(a.split(".", 2)[2] for a in args))
        if profile and kde.get("profile") and kde["profile"] != get_power_mode():
            set_power_mode(kde["profile"])
            done.append(f"power profile {kde['profile']}")
    if d["scx_sched"] is not None or d["scx_mode"] is not None:
        sx = scx_state()
        sched = d["scx_sched"] or (sx[0] if sx else None)
        mode = d["scx_mode"] or (sx[1] if sx and sched == sx[0] else "auto")
        if sched is None:
            done.append("scheduler skipped (none running)")
        elif sx == (sched, SCX_DEFAULTS) and mode not in scx_configured_modes(sched):
            pass  # an unconfigured mode is the scheduler's defaults, already running
        elif sx != (sched, mode):
            cmd = ["switch" if sx else "start", "--sched", sched, "--mode", mode]
            if DRY_RUN:
                print("[dry-run] scxctl " + " ".join(cmd), file=sys.stderr)
            else:
                r = _run(["scxctl", *cmd], timeout=15)
                if r.returncode != 0:  # some setups only allow it as root
                    _run_sudo(["scxctl", *cmd])
            done.append(f"scheduler {sched} {mode}")
    return f"display on {source}: " + ("; ".join(done) if done else "already in force")


# ---------------------------------------------------------------- extra keys (Page Up / Page Down)
# The two keys by the arrow keys are Page Up and Page Down. Each can become another
# key (kernel remap through a hwdb file, written by the root helper legion7a-keymap)
# or open an app: the key then sends Launch1 / Launch2, bound to the app in KDE's
# global shortcuts (the same entry System Settings -> Shortcuts makes).

EXTRA_KEYS = ("pageup", "pagedown")
EXTRA_KEY_LABELS = {"pageup": "Left of ↑", "pagedown": "Right of ↑"}
KEY_ACTIONS = [  # (id, label, group); the id is also the kernel key name for the remap
    ("pageup", "Page Up", "Keys"), ("pagedown", "Page Down", "Keys"),
    ("home", "Home", "Keys"), ("end", "End", "Keys"), ("insert", "Insert", "Keys"),
    ("delete", "Delete", "Keys"), ("sysrq", "Print Screen", "Keys"),
    ("playpause", "Play / pause", "Media"), ("nextsong", "Next track", "Media"),
    ("previoussong", "Previous track", "Media"), ("mute", "Mute", "Media"),
    ("volumeup", "Volume up", "Media"), ("volumedown", "Volume down", "Media"),
    ("micmute", "Microphone mute", "Media"),
    ("app", "Open an app", "Shortcut"),
]
KEY_ACTION_LABELS = {a: label for a, label, _g in KEY_ACTIONS}
LAUNCH_KEY = {"pageup": "prog1", "pagedown": "prog2"}   # what the key sends to open an app
LAUNCH_QT = {"pageup": 0x10000a3, "pagedown": 0x10000a4}  # Qt::Key_Launch1 / Key_Launch2
KEYMAP_HWDB = Path("/etc/udev/hwdb.d/90-legion7a-keys.hwdb")
KEYMAP_HELPER_DIRS = ("/usr/lib/legion7a", "/usr/local/lib/legion7a")


def normalize_keys(raw) -> dict:
    out = {}
    raw = raw if isinstance(raw, dict) else {}
    for k in EXTRA_KEYS:
        r = raw.get(k) if isinstance(raw.get(k), dict) else {}
        action = r.get("action") if r.get("action") in KEY_ACTION_LABELS else k
        app = r.get("app") if isinstance(r.get("app"), str) and r["app"].endswith(".desktop") else None
        if action == "app" and not app:
            action = k
        out[k] = {"action": action, "app": app if action == "app" else None}
    return out


def load_keys() -> dict:
    try:
        raw = json.loads(CONFIG_FILE.read_text()).get("keys", {})
    except (FileNotFoundError, ValueError, OSError):
        raw = {}
    return normalize_keys(raw)


def save_keys(keys):
    try:
        data = json.loads(CONFIG_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        data = load_config()
    data["keys"] = normalize_keys(keys)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CONFIG_FILE)


def root_helper(name):
    """A root helper's path (root-owned, so sudo may run it), or None."""
    for d in KEYMAP_HELPER_DIRS:
        p = os.path.join(d, name)
        if os.access(p, os.X_OK):
            return p
    return None


def keymap_helper():
    return root_helper("legion7a-keymap")


def installed_keymap() -> tuple:
    """What the hwdb file maps the two keys to now, e.g. ("prog1", "pagedown")."""
    found = {}
    try:
        for line in KEYMAP_HWDB.read_text().splitlines():
            m = re.match(r"\s*KEYBOARD_KEY_(7004b|7004e)=(\w+)", line)
            if m:
                found[m.group(1)] = m.group(2)
    except OSError:
        pass
    return found.get("7004b", "pageup"), found.get("7004e", "pagedown")


def wanted_keymap(keys) -> tuple:
    return tuple(LAUNCH_KEY[k] if keys[k]["action"] == "app" else keys[k]["action"] for k in EXTRA_KEYS)


def desktop_apps() -> list:
    """Installed apps as (desktop file id, name), sorted by name; hidden ones left out."""
    dirs = [Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "applications"]
    dirs += [Path(d) / "applications" for d in
             os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":") if d]
    apps = {}
    for d in dirs:
        try:
            files = sorted(d.rglob("*.desktop"))
        except OSError:
            continue
        for f in files:
            fid = str(f.relative_to(d)).replace("/", "-")
            if fid in apps:
                continue  # an earlier dir (the user's own) wins
            name, show, in_entry = None, True, False
            try:
                for line in f.read_text(errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("["):
                        in_entry = line == "[Desktop Entry]"
                        continue
                    if not in_entry:
                        continue
                    if line.startswith("Name=") and name is None:
                        name = line[5:]
                    elif line in ("NoDisplay=true", "Hidden=true") or (
                            line.startswith("Type=") and line != "Type=Application"):
                        show = False
            except OSError:
                continue
            apps[fid] = (name, show)
    return sorted(((fid, n) for fid, (n, show) in apps.items() if show and n), key=lambda a: a[1].lower())


def _kglobalaccel():
    import dbus
    return dbus.Interface(dbus.SessionBus().get_object("org.kde.kglobalaccel", "/kglobalaccel"),
                          "org.kde.KGlobalAccel")


def _set_launch_shortcut(app, name, qt_key):
    """Bind (qt_key) or unbind (None) KDE's "launch" shortcut for the app's desktop file."""
    import dbus
    ka = _kglobalaccel()
    aid = [app, "_launch", name or app, name or app]
    ka.doRegister(aid)
    keys = [dbus.Struct([dbus.Array([qt_key], signature="i")])] if qt_key else []
    # 2 | 4 = SetPresent | NoAutoloading: take these keys as given (an empty list clears),
    # not whatever KDE has saved for the action.
    ka.setShortcutKeys(aid, dbus.Array(keys, signature="(ai)"), dbus.UInt32(6))


def apply_keys(keys, previous=None) -> str:
    """Install the remap (through the root helper, only when it changes) and set KDE's
    launch shortcuts. `previous` is the saved setting before, so an app that no longer
    has a key loses its shortcut. Returns a short summary."""
    keys = normalize_keys(keys)
    previous = normalize_keys(previous or {})
    done = []
    want = wanted_keymap(keys)
    if want != installed_keymap():
        helper = keymap_helper()
        if helper is None:
            raise KbdLightError("the key remap helper isn't installed (the package or system-install.sh)")
        if DRY_RUN:
            print(f"[dry-run] sudo -n {helper} {' '.join(want)}", file=sys.stderr)
        else:
            r = _run(["sudo", "-n", helper, *want], timeout=30)
            if r.returncode != 0:
                raise KbdLightError("couldn't remap the keys: " + ((r.stderr or r.stdout).strip() or
                                    "sudo needs the legion7a sudoers rule for legion7a-keymap"))
        done.append("keys remapped")
    names = dict(desktop_apps())
    try:
        for k in EXTRA_KEYS:
            old, new = previous[k]["app"], keys[k]["app"]
            if old and old != new and not DRY_RUN:
                _set_launch_shortcut(old, names.get(old), None)
            if new and not DRY_RUN:
                _set_launch_shortcut(new, names.get(new), LAUNCH_QT[k])
            if new:
                done.append(f"{EXTRA_KEY_LABELS[k]} opens {names.get(new, new)}")
    except Exception as e:  # dbus errors: no KDE session
        raise KbdLightError(f"couldn't set the KDE shortcut: {e}") from None
    return "; ".join(done) if done else "already in force"


# ======================================================================== monitor
# Live readings for the Performance page and the HUD preview. Nothing here needs root.

def read_stat_cpu():
    """[(busy, total)] jiffies: the whole CPU first, then one per thread."""
    out = []
    try:
        for line in Path("/proc/stat").read_text().splitlines():
            if not line.startswith("cpu"):
                break
            v = [int(x) for x in line.split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            out.append((sum(v) - idle, sum(v)))
    except (OSError, ValueError):
        pass
    return out


class CpuLoad:
    """CPU load between two calls of sample(): (total %, [% per thread])."""

    def __init__(self):
        self._last = read_stat_cpu()

    def sample(self):
        now = read_stat_cpu()
        loads = []
        for (b0, t0), (b1, t1) in zip(self._last, now):
            loads.append(100.0 * (b1 - b0) / (t1 - t0) if t1 > t0 else 0.0)
        self._last = now
        return (loads[0], loads[1:]) if loads else (None, [])


def _gpu_metrics_struct():
    import ctypes as C
    U16, U32, U64 = C.c_uint16, C.c_uint32, C.c_uint64

    class GpuMetricsV3(C.Structure):
        """amdgpu's gpu_metrics_v3_0 (kernel kgd_pp_interface.h), used by Strix Halo."""
        _fields_ = [
            ("size", U16), ("format", C.c_uint8), ("content", C.c_uint8),
            ("temperature_gfx", U16), ("temperature_soc", U16), ("temperature_core", U16 * 16),
            ("temperature_skin", U16),
            ("gfx_activity", U16), ("vcn_activity", U16), ("ipu_activity", U16 * 8),
            ("core_c0_activity", U16 * 16),
            ("dram_reads", U16), ("dram_writes", U16), ("ipu_reads", U16), ("ipu_writes", U16),
            ("system_clock_counter", U64),
            ("socket_power", U32), ("ipu_power", U16), ("apu_power", U32), ("gfx_power", U32),
            ("dgpu_power", U32), ("all_core_power", U32), ("core_power", U16 * 16), ("sys_power", U16),
            ("stapm_power_limit", U16), ("current_stapm_power_limit", U16),
            ("gfxclk", U16), ("socclk", U16), ("vpeclk", U16), ("ipuclk", U16),
            ("fclk", U16), ("vclk", U16), ("uclk", U16), ("mpipu", U16),
            ("coreclk", U16 * 16), ("core_maxfreq", U16), ("gfx_maxfreq", U16),
            ("throttle_prochot", U32), ("throttle_spl", U32), ("throttle_fppt", U32),
            ("throttle_sppt", U32), ("throttle_thm_core", U32), ("throttle_thm_gfx", U32),
            ("throttle_thm_soc", U32), ("time_filter_alpha", U32),
        ]
    return GpuMetricsV3


_GPU_METRICS = None


def gpu_metrics():
    """The amdgpu metrics table (format 3: Strix Halo) as a dict, or None.
    Units: temperatures °C, powers W, clocks MHz, activity %, DRAM traffic MB/s.
    Per-core lists keep only the cores that report (8 here: one per core)."""
    global _GPU_METRICS
    dev = gpu_device()
    try:
        raw = (dev / "gpu_metrics").read_bytes()
    except (TypeError, OSError):
        return None
    if _GPU_METRICS is None:
        _GPU_METRICS = _gpu_metrics_struct()
    import ctypes
    if len(raw) < ctypes.sizeof(_GPU_METRICS) or raw[2] != 3:
        return None
    m = _GPU_METRICS.from_buffer_copy(raw)
    cores = [i for i, c in enumerate(m.coreclk) if c]
    return {
        "gfx_temp": m.temperature_gfx / 100, "soc_temp": m.temperature_soc / 100,
        "gfx_activity": m.gfx_activity, "vcn_activity": m.vcn_activity,
        "npu_activity": max(m.ipu_activity),
        "core_c0": [m.core_c0_activity[i] / 100 for i in cores],
        "dram_reads": m.dram_reads, "dram_writes": m.dram_writes,
        "socket_power": m.socket_power / 1000, "gfx_power": m.gfx_power / 1000,
        "cpu_power": m.all_core_power / 1000, "npu_power": m.ipu_power / 1000,
        "core_power": [m.core_power[i] / 1000 for i in cores],
        "gfxclk": m.gfxclk, "socclk": m.socclk, "fclk": m.fclk, "uclk": m.uclk, "vclk": m.vclk,
        "npuclk": m.ipuclk, "coreclk": [m.coreclk[i] for i in cores],
        "core_maxfreq": m.core_maxfreq, "gfx_maxfreq": m.gfx_maxfreq,
    }


def soc_power():
    """Package power now in W: the power table's fast-PPT value (what the power
    limits act on; the Legion HUD shows the same), or None."""
    try:
        b = Path("/sys/kernel/ryzen_smu_drv/pm_table").read_bytes()
        return struct.unpack_from("<4f", b)[3]
    except (OSError, struct.error):
        return None


def gpu_busy():
    """GPU load in % (amdgpu's gpu_busy_percent), or None."""
    dev = gpu_device()
    return _read_int(dev / "gpu_busy_percent") if dev else None


def gpu_temp():
    """GPU edge temperature in °C, or None."""
    dev = gpu_device()
    for f in (dev.glob("hwmon/hwmon*/temp1_input") if dev else ()):
        v = _read_int(f)
        if v is not None:
            return v / 1000
    return None


def gpu_memory():
    """{"vram_used", "vram_total", "gtt_used", "gtt_total"} in bytes. On this APU
    VRAM is the BIOS carve-out; GTT is system RAM the GPU borrows."""
    dev = gpu_device()
    return {k: (_read_int(dev / f"mem_info_{k}") if dev else None)
            for k in ("vram_used", "vram_total", "gtt_used", "gtt_total")}


def meminfo():
    """/proc/meminfo in bytes: {"MemTotal": ..., "MemAvailable": ..., ...}."""
    out = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            parts = v.split()
            if parts:
                out[k] = int(parts[0]) * (1024 if len(parts) > 1 else 1)
    except (OSError, ValueError):
        pass
    return out


def cpu_clocks():
    """Current clock of each thread in MHz (cpufreq)."""
    out = []
    for d in sorted(Path("/sys/devices/system/cpu").glob("cpu[0-9]*"), key=lambda p: int(p.name[3:])):
        v = _read_int(d / "cpufreq" / "scaling_cur_freq")
        if v is not None:
            out.append(v // 1000)
    return out


# ======================================================================== Legion HUD
# The in-game overlay (hud/: a MangoHud fork, Vulkan layer VK_LAYER_LEGION7A_hud).
# The app writes its look (hud.conf), its game list (hud-games.conf) and the
# session variable that loads it; the layer reads them.

_XDG_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
LEGION_CONFIG_DIR = _XDG_CONFIG / "legion7a"
HUD_CONF = LEGION_CONFIG_DIR / "hud.conf"
HUD_GAMES = LEGION_CONFIG_DIR / "hud-games.conf"
HUD_SEEN = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "legion7a" / "hud-seen"
HUD_ENV_FILE = _XDG_CONFIG / "environment.d" / "legion7a-hud.conf"
# The compositor never gets the variable: a fault in a layer there takes the
# whole desktop down (KWin crashed in the HUD on 2026-12-10).
HUD_KWIN_DROPIN = _XDG_CONFIG / "systemd" / "user" / "plasma-kwin_wayland.service.d" / "legion7a-hud.conf"
HUD_LAYER = "VK_LAYER_LEGION7A_hud_x86_64"
# Both are named: each program loads the one for its own architecture (the loader only
# logs the other as missing). The 32-bit one serves 32-bit games (DXVK on Proton).
HUD_LAYERS = (HUD_LAYER, "VK_LAYER_LEGION7A_hud_x86")
LSFG_CONF = _XDG_CONFIG / "lsfg-vk" / "conf.toml"

# (key, label, kind, default, low, high). Defaults match the layer's own
# (hud/src overlay_params.cpp); colours are "rrggbb", opacities 0-1.
HUD_OPTIONS = (
    # What it shows, left to right ("bool": 1 on, 0 off).
    ("legion_show_clock", "Clock", "bool", 0, None, None),
    ("legion_show_api", "Graphics API", "bool", 0, None, None),  # under the clock
    ("legion_show_cpu", "CPU", "bool", 1, None, None),
    ("legion_show_gpu", "GPU", "bool", 1, None, None),
    ("legion_show_clocks", "CPU/GPU clocks", "bool", 0, None, None),
    ("legion_show_watts", "CPU/GPU watts", "bool", 0, None, None),
    ("legion_show_power", "Total power", "bool", 1, None, None),
    ("legion_show_memory", "Memory", "bool", 0, None, None),
    ("legion_show_frametime", "Frametime", "bool", 1, None, None),
    ("legion_show_graph", "Frametime graph", "bool", 0, None, None),  # along the bottom
    # How it looks.
    ("legion_scale", "Overall size", "float", 1.0, 0.5, 4.0),
    ("legion_row_font", "CPU/GPU text", "px", 14, 5, 40),
    ("legion_big_font", "Power text", "px", 18, 5, 60),
    ("legion_clock_font", "Clock", "px", 0, 0, 80),  # 0: Auto, the power text size
    ("legion_fps_font", "FPS", "px", 0, 0, 80),  # 0: Auto, as large as fits, centred
    ("legion_small_font", "Frametime text", "px", 10, 4, 40),
    ("legion_bar_width", "Bar width", "px", 40, 10, 200),
    ("legion_bar_height", "Bar height", "px", 16, 4, 60),
    ("legion_bar_radius", "Bar corners", "px", 2, 0, 20),
    ("legion_pad_x", "Padding, sides", "px", 5, 0, 40),
    ("legion_pad_y", "Padding, top and bottom", "px", 3, 0, 40),
    # MangoHud's own options: move the whole HUD in from the screen's top-left corner.
    ("offset_x", "Left margin", "px", 0, 0, 2000),
    ("offset_y", "Top margin", "px", 0, 0, 2000),
    ("legion_col_gap", "Column gap", "px", 6, 0, 60),
    ("legion_power_gap", "Gap before power", "px", 16, 0, 100),
    ("legion_row_gap", "Row gap", "px", 2, 0, 40),
    ("legion_radius", "Box corners", "px", 4, 0, 30),
    ("legion_bg_color", "Background colour", "color", "020202", None, None),
    ("legion_bg_alpha", "Background opacity", "alpha", 0.5, 0, 1),
    ("legion_text_color", "Text colour", "color", "ffffff", None, None),
    ("legion_text_alpha", "Text opacity", "alpha", 0.5, 0, 1),
    ("legion_bar_color", "Bar colour", "color", "ff5800", None, None),
    ("legion_bar_alpha", "Bar opacity", "alpha", 0.4, 0, 1),
    ("legion_graph_height", "Graph height", "px", 24, 6, 200),
    ("legion_graph_color", "Graph colour", "color", "ff5800", None, None),
    ("legion_graph_alpha", "Graph opacity", "alpha", 0.8, 0, 1),
)
HUD_DEFAULTS = {k: d for k, _l, _t, d, _lo, _hi in HUD_OPTIONS}


def _hud_value(kind, text, default):
    try:
        if kind == "color":
            t = text.strip().lstrip("#").lower()
            int(t, 16)
            return t.rjust(6, "0")[-6:]
        v = float(text)
        if kind == "bool":
            return 1 if v else 0
        return int(round(v)) if kind == "px" else v
    except ValueError:
        return default


def load_hud() -> dict:
    """The HUD's look: every HUD_OPTIONS key, from hud.conf or the default."""
    out = dict(HUD_DEFAULTS)
    kinds = {k: t for k, _l, t, *_ in HUD_OPTIONS}
    try:
        for line in HUD_CONF.read_text().splitlines():
            k, _, v = line.partition("=")
            k = k.strip()
            if k in kinds:
                out[k] = _hud_value(kinds[k], v, HUD_DEFAULTS[k])
    except OSError:
        pass
    return out


def _write_atomic(path: Path, text: str):
    if DRY_RUN:
        print(f"[dry-run] write {path}", file=sys.stderr)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def save_hud(values: dict):
    """Write the HUD's look to hud.conf, keeping any other lines (MangoHud
    options added by hand). A running game picks it up at once."""
    kept = []
    try:
        kept = [ln for ln in HUD_CONF.read_text().splitlines()
                if ln.strip() and ln.partition("=")[0].strip() not in HUD_DEFAULTS
                and not ln.startswith("# Legion HUD")]
    except OSError:
        pass
    lines = ["# Legion HUD look, written by the Legion 7a app"]
    for k, _l, kind, d, _lo, _hi in HUD_OPTIONS:
        v = values.get(k, d)
        lines.append(f"{k}={v}" if kind == "color" else f"{k}={int(bool(v))}" if kind == "bool"
                     else f"{k}={int(v)}" if kind == "px" else f"{k}={float(v):g}")
    _write_atomic(HUD_CONF, "\n".join(lines + kept) + "\n")


# Frame limiter: MangoHud's own fps_limit, read from hud.conf by the layer (a
# running game picks up a change at once). The layer sits below frame generation,
# so the cap counts generated frames too: it limits what reaches the screen.
HUD_FPS_LIMIT_RANGE = (20, 500)


def load_hud_fps_limit() -> int:
    """The HUD's frame limit in fps; 0 = off."""
    try:
        for line in HUD_CONF.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "fps_limit":
                first = v.split(",")[0].strip()
                return max(0, int(round(float(first)))) if first else 0
    except (OSError, ValueError):
        pass
    return 0


def save_hud_fps_limit(fps: int):
    """Set the HUD's frame limit (0 = off), leaving the rest of hud.conf alone."""
    fps = int(fps)
    if fps > 0:
        fps = max(HUD_FPS_LIMIT_RANGE[0], min(HUD_FPS_LIMIT_RANGE[1], fps))
    try:
        lines = HUD_CONF.read_text().splitlines()
    except OSError:
        lines = ["# Legion HUD look, written by the Legion 7a app"]
    lines = [ln for ln in lines if ln.partition("=")[0].strip() not in ("fps_limit", "fps_limit_method")]
    if fps > 0:
        lines.append(f"fps_limit={fps}")
    _write_atomic(HUD_CONF, "\n".join(lines) + "\n")


def load_hud_games():
    """(all_games, [program names]) from hud-games.conf."""
    all_games, names = False, []
    try:
        for line in HUD_GAMES.read_text().splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("all_games="):
                all_games = s.partition("=")[2].strip() == "1"
            elif s not in names:
                names.append(s)
    except OSError:
        pass
    return all_games, names


def save_hud_games(all_games: bool, names):
    """Write the game list. It takes effect when a game starts."""
    seen, out = set(), []
    for n in names:
        n = n.strip()
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    _write_atomic(HUD_GAMES, "# Legion HUD games, written by the Legion 7a app: one program per line\n"
                             f"all_games={1 if all_games else 0}\n" + "".join(n + "\n" for n in out))


# Programs the layer gets loaded into that are never games (it records every one).
HUD_NOT_GAMES = {"vulkaninfo", "vkcube", "steamwebhelper", "steam", "Steam.exe", "explorer.exe",
                 "services.exe", "winedevice.exe", "plugplay.exe", "svchost.exe", "rpcss.exe",
                 "tabtip.exe", "conhost.exe", "start.exe", "wineboot.exe", "rundll32.exe"}


def hud_seen():
    """Programs the HUD layer has been loaded into, oldest first."""
    try:
        names = [ln.strip() for ln in HUD_SEEN.read_text().splitlines() if ln.strip()]
    except OSError:
        return []
    return [n for n in names if n not in HUD_NOT_GAMES]


def lsfg_games():
    """Program names lsfg-vk generates frames for (every profile's active_in)."""
    try:
        import tomllib
        data = tomllib.loads(LSFG_CONF.read_text())
    except (OSError, ValueError, ImportError):
        return []
    out = []
    for prof in data.get("profile", []):
        for n in prof.get("active_in", []):
            if isinstance(n, str) and n not in out:
                out.append(n)
    return out


def hud_installed() -> bool:
    """Is the Legion HUD layer installed (for this user or system-wide)?"""
    dirs = (Path.home() / ".local/share/vulkan/explicit_layer.d", Path("/usr/share/vulkan/explicit_layer.d"))
    return any(any(d.glob("LegionHud*.json")) for d in dirs)


def hud_enabled() -> bool:
    """Is the HUD switched on for future logins (the environment.d file)?"""
    try:
        return HUD_LAYER in HUD_ENV_FILE.read_text()
    except OSError:
        return False


def hud_active_now() -> bool:
    """Is the layer already in this login session's environment?"""
    return HUD_LAYER in os.environ.get("VK_INSTANCE_LAYERS", "").split(":")


def set_hud_enabled(on: bool):
    """Make the HUD layer loadable in games from the next login on.
    VK_INSTANCE_LAYERS puts it below frame-generation layers such as lsfg-vk,
    so it counts generated frames. The variable reaches the whole session
    except KWin (a systemd drop-in unsets it there), and the layer refuses to
    load into any program that isn't a chosen game, so none of it runs in
    desktop programs; the game list and Global Enable decide where it draws."""
    if DRY_RUN:
        print(f"[dry-run] HUD {'on' if on else 'off'}: {HUD_ENV_FILE}, {HUD_KWIN_DROPIN}", file=sys.stderr)
        return
    if on:
        _write_atomic(HUD_KWIN_DROPIN, "# Legion HUD (Legion 7a app): keep the overlay layer out of the compositor\n"
                                       "[Service]\nUnsetEnvironment=VK_INSTANCE_LAYERS\n")
        _write_atomic(HUD_ENV_FILE, "# Legion HUD (Legion 7a app): load the overlay layer below frame generation\n"
                                    f"VK_INSTANCE_LAYERS=${{VK_INSTANCE_LAYERS:+$VK_INSTANCE_LAYERS:}}{':'.join(HUD_LAYERS)}\n")
    else:
        for f in (HUD_ENV_FILE, HUD_KWIN_DROPIN):
            try:
                f.unlink()
            except FileNotFoundError:
                pass


def hud_kwin_guarded() -> bool:
    """Is the KWin drop-in in place (it was added after the first HUD release)?"""
    return HUD_KWIN_DROPIN.exists()


def hud_running():
    """Games showing the HUD now: [{"pid", "name", "fps", "frametime"}]. Files
    left by processes that have ended are removed."""
    rt = os.environ.get("XDG_RUNTIME_DIR")
    if not rt:
        return []
    out = []
    for f in Path(rt, "legion7a-hud").glob("[0-9]*"):
        if not f.name.isdigit():
            continue
        if not Path("/proc", f.name).exists():
            try:
                f.unlink()
            except OSError:
                pass
            continue
        try:
            name, fps, ft = f.read_text().rstrip("\n").split("\t")
            out.append({"pid": int(f.name), "name": name, "fps": float(fps), "frametime": float(ft)})
        except (OSError, ValueError):
            continue
    return out
