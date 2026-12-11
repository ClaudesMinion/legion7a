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

| Tuning: Extreme | Tuning: Battery |
|---|---|
| ![Extreme tuning](docs/screenshots/tuning-extreme.png) | ![Battery tuning](docs/screenshots/tuning-battery.png) |

| Fan control | Display |
|---|---|
| ![Fan control page](docs/screenshots/fan-control.png) | ![Display page](docs/screenshots/display.png) |

| System | |
|---|---|
| ![System page](docs/screenshots/system.png) | |

## What it does

**Power modes**
- Power saver, Balanced, Performance, plus **Extreme** (firmware `max-power`),
  only on the 180 W Legion adapter.
- The firmware also has a `custom` profile, which the app doesn't use: whatever
  its power limits are set to, it caps the chip at about 60 W (measured with a
  game running: about 57 W and a 1.95 GHz CPU, against about 105 W and 4.7 GHz
  in Performance). If the firmware is found in it (set from Windows, say), the
  service moves it to Performance.
- Keeps Fn+Q, the Fn+Q light, KDE's power-mode menu, `powerprofilesctl` and
  tuned in sync, with KDE popups for every change, including Fn+Q.
- At login the mode KDE's energy settings pick wins, and the firmware is set to
  match it.
- One consistency check 3 s after the last change; no polling (the one
  exception is a running fan curve, below).

**Per-mode tuning**, kept separately for AC and battery (battery: Power saver
and Balanced only)
- Power limits (sustained / slow / fast) for Power saver and Extreme, via
  ryzenadj. Balanced and Performance are greyed out: the firmware always
  overrides their limits, even with the BIOS's Smart Power off (tested: a higher
  sustained limit is pulled back to the firmware's own within minutes, under load
  and well below the temperature limit).
- Extreme also has a CPU temperature failsafe (60-100 °C, default 100 °C,
  sent with ryzenadj `--tctl-temp`); the other modes keep the firmware's 100 °C.
- Curve Optimizer undervolt (0 to -35), each mode with its own switch. -20 was
  verified stable in extended testing; the range now reaches -35 to find the
  limit of each laptop, so step down gradually. Moving it
  applies it 2 s later, as a test only; the slider stays grey until you press
  the Undervolt box's Save, which keeps it for boot and mode changes. So if a
  test freezes the laptop, it restarts on the last saved value instead of
  crashing again at boot.
- CPU boost, minimum and maximum clock.
- GPU (Radeon 8060S) performance level: Automatic, Lowest clocks, Highest clocks, or
  a clock range (600-3000 MHz) the driver stays within. Set through the graphics
  driver itself, so it doesn't carry ryzenadj's collision risk.
- Battery only: a Wi-Fi power saving switch for each mode (off at first). The
  service turns it on when that mode is in use on battery, again after every
  Wi-Fi reconnect (NetworkManager resets it), and always off on AC. It needs
  `iw`. Only the Wi-Fi radio's own power save is touched, not PCIe power saving
  (ASPM) or Bluetooth autosuspend, which can make the MT7925 drop out.
- Settings are sent 3 s after a mode switch settles, and only what changed is
  sent: ryzenadj talks to the chip's power controller without coordinating with
  the graphics driver, and a collision there can freeze the laptop.

**Fan control** (a curve for each power mode, on both fans)
- A 4-point fan curve (CPU temperature to fan speed, 1700-5700 RPM) for each
  power mode, turned on per mode (all off at first; the default follows the
  firmware's own fan table: 44 °C 2300, 62 °C 3200, 70 °C 4900, 74 °C 5700 RPM), edited by
  dragging points on a graph or with the sliders. Between points the fan
  follows the straight line; below the first and above the last it holds flat.
- Temperature smoothing 1-10 s: the curve uses the average CPU temperature
  over that many seconds (1 = the latest reading only), so the split-second
  spikes the CPU sensor shows whenever a program starts barely move the fans,
  and the fans rise and fall smoothly with real changes. Once a reading reaches
  the curve's top point, the fans go straight to that speed without waiting
  for the average.
- The service reads the temperature once a second, but only while a mode with
  its curve on is active. If either fan keeps running well above the curve's
  speed for 30 s, it sends the speed again. Switching to a mode without a curve,
  suspend, stopping the service or any error hands both fans straight back to
  the firmware.
- Both fans get the curve's speed. The kernel driver only offers the left fan:
  the firmware's capability list marks the right one unsupported, though its
  WMI method sets it like the left one. A small root helper, `legion7a-fan`,
  sets it through the `acpi_call` module (`acpi_call-dkms`). Setting the left
  fan alone is worse than nothing (in Extreme the firmware then runs the right
  one at full speed), so without the helper the curves stay off.
- Modes with their curve off keep the firmware's fan behaviour.

**Display** (separate AC and battery settings, switched on plug / unplug)
- Refresh rate, adaptive sync (Never / Always / Automatic), HDR with wide colour,
  and backlight power saving (ABM, off or levels 1-4), set through
  `kscreen-doctor` 3 s after the power source changes and 10 s after login.
  Only what differs is changed; every setting can be left as "Don't change".
- Brightness and power profile are KDE's own energy settings: the page reads and
  writes them there, so System Settings and the app always agree, and KDE applies
  them. At login the service also re-applies the brightness, which KDE's own
  write can lose while the panel is still starting.
- Replaces per-source shell scripts in KDE's "Run script" energy setting.

**Battery and system**
- Battery charging on the Power mode page: Standard, Rapid charge, or
  Conservation (stops at about 80% to extend battery life); one at a time.
- System page: battery health (charge cycles, capacity compared with new) and
  the BIOS and EC firmware versions.
- Fn lock, Always-on USB (charging from USB while off or asleep) and a camera
  switch that cuts the webcam's power in the firmware. The firmware keeps these,
  and the charge mode, after a restart.
- CPU scheduler: the sched_ext scheduler and mode (`scxctl`) for AC and for
  battery, switched with the display settings.
- Restart into BIOS setup, for the settings Linux can't change on this laptop
  (graphics memory size, virtualization, Secure Boot, boot options).
- Restart into Windows, on dual-boot machines: sets the firmware's one-time next
  start (UEFI BootNext) to Windows Boot Manager, so the restart after that comes
  back to Linux. The button only appears when the firmware has a Windows Boot
  Manager entry whose partition still exists (needs `efibootmgr`).

**Keyboard lighting** (ITE 048d:c115, HID LampArray)
- Colour by hex, 8 brightness steps, on/off, or hand back to the keyboard's own
  effects; separate AC and battery profiles applied automatically.

**Power light** (the Fn+Q light on the power button)
- Its brightness in 4 steps, beside the keyboard's on the Keyboard page, kept in
  the same AC and battery profiles. Its colour always follows the power mode.
- Set through the firmware's lighting method by the `legion7a-fan` helper. The
  firmware ignores it unless the BIOS setting for the power button light allows
  it; left unset, the light stays as the firmware has it.

**The two keys beside the up arrow** (Page Up and Page Down)
- On the Keyboard page, next to a drawing of the arrow keys: each can stay as it
  is, become another key (Home, End, Insert, Delete, Print Screen), a media key
  (play/pause, next/previous track, mute, volume, microphone mute), or open any
  installed app.
- The remap is a hwdb file (`/etc/udev/hwdb.d/90-legion7a-keys.hwdb`), written by
  a small root helper, `legion7a-keymap`, that accepts only those key names. It
  applies everywhere, including the login screen. Opening an app sets the key to
  a spare Launch key and binds it as that app's launch shortcut in KDE (also shown
  under System Settings -> Shortcuts).

## Requirements

- Lenovo Legion 7 15ASH11 (83V9), AMD Ryzen AI Max
- A recent kernel with the `lenovo-wmi-gamezone` and `lenovo-wmi-other` drivers
  (tested on 7.3; fan control needs `lenovo-wmi-other`'s fan support and
  `acpi_call-dkms` for the right fan)
- KDE Plasma 6 (mode-change popups; `kscreen-doctor` and KDE's energy settings
  for the Display page)
- Optional: `scxctl` (sched_ext schedulers, e.g. CachyOS's `scx-tools`) for the
  CPU scheduler setting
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
sudo ./system-install.sh              # udev rules, tuned profiles, sudoers + polkit rules
systemctl --user restart kbdlightd
```

## Pieces

| File | What it is |
|---|---|
| `kbdlight-gui` | The Legion 7a app (Power mode, Tuning, Fan control, Display, Keyboard, System pages) |
| `legion7a-keymap` | Root helper (run through sudo) that remaps the two keys beside the up arrow |
| `legion7a-bootnext` | Root helper (run through sudo) that sets Windows as the next start, once |
| `legion7a-fan` | Root helper (run through sudo) that sets and reads the right fan, which the kernel driver leaves out, and the power light's brightness |
| `legion7a-wifi` | Root helper (run through sudo) that turns Wi-Fi power saving on or off |
| `kbdlight` | Command line: `power`, `tune`, `fan`, `charge`, `system`, `set`, `profile`, `status`, ... |
| `kbdlightd` + `kbdlightd.service` | User service: applies profiles, tuning and display settings, syncs Fn+Q |
| `kbdlight_core.py` | Shared library |
| `legion7a_ui.py` | The window's look: dark theme, icons and widgets of its own |
| `co_verify.py`, `tune_sweep.py` | `kbdlight tune verify` (undervolt check) and `kbdlight tune sweep` |
| `70-kbdlight.rules` | Keyboard access for the logged-in user |
| `71-legion7a-extreme.rules` | Lets `wheel` switch firmware power modes |
| `72-legion7a-settings.rules` | Lets `wheel` set the fan speed, the GPU level and clock range, the battery charge mode, Fn lock, Always-on USB and the camera switch |
| `tuned/` | `legion-*` tuned profiles, `ppd.conf` mapping, and `fit-base.sh` (stock tuned bases off CachyOS) |
| `packaging/` | Arch PKGBUILD, the sudoers rule (ryzenadj, cpupower, scxctl, legion7a-keymap, legion7a-bootnext, legion7a-fan, legion7a-wifi) and the polkit rule for the CPU scheduler |

## Licence

GPL-3.0-or-later. See `LICENSE`.
