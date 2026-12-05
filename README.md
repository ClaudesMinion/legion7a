# Legion 7a

A control app for the **Lenovo Legion 7 15ASH11** (machine type **83V9**) with an
**AMD Ryzen AI Max** (Strix Halo) APU, on Linux with KDE Plasma.

> **This is made for one laptop only.** The power-table fields, firmware power
> modes, current limits and keyboard device it uses were measured on the
> Legion 7 15ASH11 (83V9, Ryzen AI Max+ 388 / Radeon 8060S). On any other model
> the app shows a warning; power and tuning settings may not work there, or may
> be unsafe. Not affiliated with or endorsed by Lenovo or AMD.
**Should work with AI Max 392 variant but untested at this time**
> 
## Verified on

Every setting in this app (power modes, firmware limits, power-table fields,
current and temperature limits, undervolt, fan control, keyboard) was checked on exactly this
system. Other BIOS or EC versions may change firmware behaviour.

| | Version |
|---|---|
| Laptop | Lenovo Legion 7 15ASH11, machine type 83V9 |
| CPU / GPU | AMD Ryzen AI Max+ 388 / Radeon 8060S (Strix Halo) |
| BIOS | UACN28WW (1.28, 2026-08-20) |
| EC firmware | 1.27 |
| SMU firmware | 10.100.11.0, power table version 0x64010c |
| Kernel | 7.3.7 (CachyOS) |
| ryzenadj / ryzen_smu | 0.19.0 / ryzen_smu-dkms-git r191 |
| tuned / tuned-ppd | 2.27.0 (CachyOS `tuned-cachy`) |
| Desktop | KDE Plasma 6.8.3, Wayland |

## Screenshots

| Power mode | Keyboard |
|---|---|
| ![Power mode tab](docs/screenshots/power-mode.png) | ![Keyboard tab](docs/screenshots/keyboard.png) |

| Tuning: Power saver (AC) | Tuning: Balanced (limits locked) |
|---|---|
| ![Power saver tuning](docs/screenshots/tuning-power-saver.png) | ![Balanced tuning](docs/screenshots/tuning-balanced.png) |

| Tuning: Custom | Tuning: Battery |
|---|---|
| ![Custom tuning](docs/screenshots/tuning-custom.png) | ![Battery tuning](docs/screenshots/tuning-battery.png) |

| Fan Control: Custom mode | System |
|---|---|
| ![Fan Control tab](docs/screenshots/fan-control.png) | ![System page](docs/screenshots/system.png) |

## What it does

**Power modes**
- Power saver, Balanced, Performance, plus **Extreme** (firmware `max-power`) and
  **Custom** (firmware `custom`), both only on the 180 W Legion adapter.
- Keeps Fn+Q, the Fn+Q light, KDE's power-mode menu, `powerprofilesctl` and
  tuned in sync, with KDE popups for every change, including Fn+Q.
- At login the mode KDE's energy settings pick wins, and the firmware is set to
  match it.
- One consistency check 3 s after the last change; no polling (the one
  exception is the Custom mode fan curve, below).

**Per-mode tuning**, kept separately for AC and battery (battery: Power saver
and Balanced only)
- Power limits (sustained / slow / fast) for Power saver and Extreme, via
  ryzenadj. Balanced and Performance are greyed out: the firmware keeps
  re-tuning their limits itself.
- **Custom mode**: fixed power limits through Lenovo's own firmware settings
  (sustained 40-125 W, slow 55-145 W, fast 66-165 W), the same current limits as
  Performance/Extreme (TDC 160 A, EDC 270 A) and a CPU temperature failsafe
  (60-100 °C, default 100 °C).
- Curve Optimizer undervolt (0 to -20), each mode with its own switch. Moving it
  applies it 2 s later, as a test only; the slider stays grey until you press
  the Undervolt box's Save, which keeps it for boot and mode changes. So if a
  test freezes the laptop, it restarts on the last saved value instead of
  crashing again at boot.
- CPU boost, minimum and maximum clock.
- GPU (Radeon 8060S) performance level: Automatic, Lowest clocks, Highest clocks, or
  a clock range (600-3000 MHz) the driver stays within. Set through the graphics
  driver itself, so it doesn't carry ryzenadj's collision risk.
- Settings are sent 3 s after a mode switch settles, and only what changed is
  sent: ryzenadj talks to the chip's power controller without coordinating with
  the graphics driver, and a collision there can freeze the laptop.

**Fan control** (Custom mode only)
- A 4-point fan curve (CPU temperature to fan speed, 1700-5700 RPM), edited by
  dragging points on a graph or with the sliders. Between points the fan
  follows the straight line; below the first and above the last it holds flat.
- Temperature smoothing 1-10 s: the curve uses the average CPU temperature
  over that many seconds (1 = the latest reading only), so the split-second
  spikes the CPU sensor shows whenever a program starts barely move the fans,
  and the fans rise and fall smoothly with real changes. Once a reading reaches
  the curve's top point, the fans go straight to that speed without waiting
  for the average.
- The service reads the temperature once a second, but only while Custom mode
  is active and the curve is on. Leaving Custom, suspend, stopping the service
  or any error hands the fan straight back to the firmware.
- The curve overrides the firmware's fan control while it runs. All other modes
  keep the firmware's fan behaviour.

**Battery and system**
- Battery charging on the Power mode page: Standard, Rapid charge, or
  Conservation (stops at about 80% to extend battery life); one at a time.
- System page: Fn lock and Always-on USB (charging from USB while off or
  asleep). The firmware keeps these, and the charge mode, after a restart.
- Restart into BIOS setup, for the settings Linux can't change on this laptop
  (graphics memory size, virtualization, Secure Boot, boot options).

**Keyboard lighting** (ITE 048d:c115, HID LampArray)
- Colour by hex, 8 brightness steps, on/off, or hand back to the keyboard's own
  effects; separate AC and battery profiles applied automatically.

## Requirements

- Lenovo Legion 7 15ASH11 (83V9), AMD Ryzen AI Max
- A recent kernel with the `lenovo-wmi-gamezone` and `lenovo-wmi-other` drivers
  (tested on 7.3; fan control needs `lenovo-wmi-other`'s fan support)
- KDE Plasma 6 (for the mode-change popups)
- Python 3, PySide6, dbus-python, PyGObject, pyudev
- `tuned` and `tuned-ppd` (power-profiles API)
- `ryzenadj` and the `ryzen_smu` kernel module
- `cpupower`

## Install

See **[INSTALL.md](INSTALL.md)** for step-by-step instructions for Arch /
CachyOS, Fedora, openSUSE Tumbleweed, Ubuntu and Debian.

In short, on Arch-based systems:

```sh
cd packaging/arch
makepkg -si
```

On other distros, from the checkout, after installing the dependencies:

```sh
./install.sh                          # app, CLI, user service, launcher (as yourself)
sudo ./system-install.sh --sudoers    # udev rules, tuned profiles, sudoers rule
systemctl --user restart kbdlightd
```

## Pieces

| File | What it is |
|---|---|
| `kbdlight-gui` | The Legion 7a app (Power mode, Tuning, Fan Control, Keyboard, System pages) |
| `kbdlight` | Command line: `power`, `tune`, `fan`, `charge`, `system`, `set`, `profile`, `status`, ... |
| `kbdlightd` + `kbdlightd.service` | User service: applies profiles and tuning, syncs Fn+Q |
| `kbdlight_core.py` | Shared library |
| `legion7a_ui.py` | The window's look: dark theme, icons and custom widgets |
| `co_verify.py`, `tune_sweep.py` | `kbdlight tune verify` (undervolt check) and `kbdlight tune sweep` |
| `70-kbdlight.rules` | Keyboard access for the logged-in user |
| `71-legion7a-extreme.rules` | Lets `wheel` switch firmware power modes |
| `72-legion7a-custom.rules` | Lets `wheel` set Custom mode's firmware power limits, the fan speed, the GPU level and clock range, the battery charge mode, Fn lock and Always-on USB |
| `tuned/` | `legion-*` tuned profiles, `ppd.conf` mapping, and `fit-base.sh` (stock tuned bases off CachyOS) |
| `packaging/` | Arch PKGBUILD and the sudoers example |

## Licence

GPL-3.0-or-later. See `LICENSE`.
