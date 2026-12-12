# Installing Legion 7a

Legion 7a is made for one laptop: the **Lenovo Legion 7 15ASH11** (machine type
83V9, AMD Ryzen AI Max). It needs the same pieces on every distro: a recent
kernel with Lenovo's WMI drivers, tuned with its power-profiles bridge
(`tuned-ppd`), `ryzenadj` with the `ryzen_smu` kernel module, `cpupower`, and
Python 3 with PySide6.

| Distro | Status |
|---|---|
| CachyOS | Developed and tested here |
| Arch Linux, EndeavourOS, other Arch-based | Same package; not tested on plain Arch |
| Fedora 41 or newer | Untested; every dependency is packaged |
| openSUSE Tumbleweed | Untested; every dependency is packaged |
| Ubuntu 26.04 LTS or newer | Untested; needs the universe repository |
| Debian testing / unstable | Untested; Debian 13 stable has no `tuned-ppd` package |

The desktop is assumed to be **KDE Plasma 6**: the app's mode-change popups use
Plasma's on-screen display. On other desktops the app and the service still
run, without those popups (untested).

On distros other than CachyOS, the `legion-*` tuned profiles automatically build
on tuned's stock profiles (`powersave`, `balanced`, `balanced-battery`,
`throughput-performance`) instead of CachyOS's.

## 1. Check the kernel

The laptop needs a recent kernel (tested on 7.3). Check that the Lenovo drivers
the app relies on are there:

```sh
cat /sys/class/platform-profile/*/name     # should list lenovo-wmi-gamezone
ls /sys/class/firmware-attributes/         # should list lenovo-wmi-other-0
grep -l lenovo_wmi_other /sys/class/hwmon/*/name   # fan control
```

If the first two are missing, update the kernel first. If only the fan check
finds nothing, everything except the Fan Control tab works. The fan curves also
need `acpi_call-dkms` (on Arch and CachyOS, not plain `acpi_call`, which pulls
in the stock kernel), so they can set the right fan.

## 2. Install the dependencies

### Arch Linux, CachyOS, EndeavourOS

`ryzenadj` and `ryzen_smu-dkms-git` come from the AUR (use your AUR helper):

```sh
paru -S ryzenadj ryzen_smu-dkms-git
```

Everything else is pulled in by the package in step 3.

### Fedora 41+

Fedora already uses `tuned-ppd` for power profiles.

```sh
sudo dnf install git python3-pyside6 python3-dbus python3-gobject python3-pyudev \
    tuned tuned-ppd kernel-tools cmake gcc gcc-c++ pciutils-devel dkms kernel-devel
```

### openSUSE Tumbleweed

`tuned-ppd` replaces `power-profiles-daemon`; let zypper remove it if asked.

```sh
sudo zypper install git python3-PySide6 python3-dbus-python python3-gobject python3-pyudev \
    tuned tuned-ppd cpupower cmake gcc gcc-c++ pciutils-devel dkms kernel-default-devel
```

### Ubuntu 26.04+

`tuned-ppd` replaces `power-profiles-daemon`; apt removes it.

```sh
sudo add-apt-repository universe
sudo apt install git python3-pyside6.qtwidgets python3-pyside6.qtdbus python3-pyside6.qtsvg python3-dbus python3-gi \
    python3-pyudev tuned tuned-ppd linux-tools-common linux-tools-$(uname -r) \
    cmake build-essential libpci-dev dkms linux-headers-$(uname -r)
```

### Debian testing / unstable

```sh
sudo apt install git python3-pyside6.qtwidgets python3-pyside6.qtdbus python3-pyside6.qtsvg python3-dbus python3-gi \
    python3-pyudev tuned tuned-ppd linux-cpupower \
    cmake build-essential libpci-dev dkms linux-headers-$(uname -r)
```

### Then, on every distro: turn on tuned

```sh
sudo systemctl enable --now tuned tuned-ppd
```

## 3. ryzenadj and ryzen_smu (not Arch)

Arch-based systems got these from the AUR in step 2. Elsewhere, build them from
source. `ryzenadj` sets the power, current and temperature limits and the
undervolt. `ryzen_smu` is the kernel module it talks to the chip through; the
app also reads the chip's live limits from it.

**ryzenadj** ([FlyGoat/RyzenAdj](https://github.com/FlyGoat/RyzenAdj); version
0.19.0 or newer for this chip):

```sh
git clone https://github.com/FlyGoat/RyzenAdj.git
cd RyzenAdj && mkdir build && cd build
cmake -DCMAKE_BUILD_TYPE=Release .. && make
sudo install -m755 ryzenadj /usr/local/bin/ryzenadj
cd ../..
```

**ryzen_smu** ([amkillam/ryzen_smu](https://github.com/amkillam/ryzen_smu)),
built with DKMS so it is rebuilt for new kernels:

```sh
git clone https://github.com/amkillam/ryzen_smu.git
cd ryzen_smu && sudo make dkms-install && cd ..
sudo modprobe ryzen_smu
ls /sys/kernel/ryzen_smu_drv/pm_table   # should exist
```

If it isn't loaded after a reboot, load it at boot:

```sh
echo ryzen_smu | sudo tee /etc/modules-load.d/ryzen_smu.conf
```

With **Secure Boot** on, the module only loads once your DKMS signing key is
enrolled. Follow your distro's DKMS and Secure Boot instructions (usually
`sudo mokutil --import` on the key DKMS created, then a reboot).

## 4. Install Legion 7a

### Arch-based: the package

```sh
git clone https://github.com/ClaudesMinion/legion7a.git
cd legion7a/packaging/arch
makepkg -si
```

The package sets up passwordless settings changes for `wheel` by itself
(`/etc/sudoers.d/legion7a`, checked with `visudo` first, and a polkit rule for
the CPU scheduler). Then follow the steps it prints: tuned's `ppd.conf` and
starting the user service.

### Every other distro: from the checkout

```sh
git clone https://github.com/ClaudesMinion/legion7a.git
cd legion7a
./install.sh                          # app, CLI, user service, launcher (as yourself)
sudo ./system-install.sh              # udev rules, tuned profiles, sudoers + polkit rules
systemctl --user restart kbdlightd
```

What `system-install.sh` does as root:
- Installs the udev rules into `/etc/udev/rules.d`. They give your admin group
  (`wheel`, or `sudo` on Debian and Ubuntu) access to the firmware power modes,
  the fan speed, the GPU settings, the battery
  charge mode, Fn lock, Always-on USB and the camera switch.
- Installs the key remap helper as `/usr/local/lib/legion7a/legion7a-keymap`
  (root-owned). It only writes `/etc/udev/hwdb.d/90-legion7a-keys.hwdb`.
- Installs the Windows restart helper as `/usr/local/lib/legion7a/legion7a-bootnext`
  (root-owned). It takes no arguments and only sets the firmware's one-time
  next start (UEFI BootNext) to Windows Boot Manager.
- Installs the fan helper as `/usr/local/lib/legion7a/legion7a-fan`
  (root-owned). It only sets or reads fan 1 or 2, to 0 or 1700-5700 RPM, and
  the power light's brightness (1-4), through `acpi_call`, and only on the 83V9.
- Installs the Wi-Fi helper as `/usr/local/lib/legion7a/legion7a-wifi`
  (root-owned). It only turns Wi-Fi power saving on or off, with `iw`.
- Installs the `legion-*` tuned profiles into `/etc/tuned/profiles`.
- Points `/etc/tuned/ppd.conf` at those profiles. The original is kept as
  `ppd.conf.orig`.
- Writes `/etc/sudoers.d/legion7a` (checked with `visudo` first). It lets the
  admin group run `ryzenadj`, `cpupower`, `scxctl` and the four helpers
  without a password, and nothing else.
- Writes `/etc/polkit-1/rules.d/50-legion7a.rules`, so the admin group can
  switch the CPU scheduler without a password.
- With `--no-sudoers`, skips those two; see `packaging/sudoers.example` and
  `packaging/50-legion7a.rules` to write them yourself.

Your user must be in that admin group. Log out and back in after adding it.

## 5. Check it

```sh
kbdlight status   # laptop model, BIOS, keyboard access, power mode
kbdlight tune     # per-mode tuning
kbdlight fan      # the current mode's fan curve and both fans now
```

Then open **Legion 7a** from the application menu.

## Optional: the in-game HUD (Arch)

Legion HUD is the overlay the Performance page controls: CPU and GPU load and
temperature, SoC power, FPS and frametime. It's a patched MangoHud that installs
only its own Vulkan layer, so it sits alongside a stock `mangohud`.

```sh
cd legion7a/packaging/arch-hud
makepkg -si
```

This installs `legion7a-hud` and `lib32-legion7a-hud` (for 32-bit games on
Proton). Then turn on **Load the HUD into games** on the Performance page and log
out and back in. The HUD is loaded below frame-generation layers such as
lsfg-vk, so its FPS counts generated frames. The layer refuses to load into
anything that isn't a chosen game, and the app keeps it out of KWin entirely
(`~/.config/systemd/user/plasma-kwin_wayland.service.d/legion7a-hud.conf`), so a
fault in it can't take the desktop down.

**Global Enable** shows it in every Steam and Proton game (a Windows program
under Wine or Proton, or anything Steam starts as a game). With it off, choose
games in their Steam launch options:

- `LEGION_HUD=1 %command%` shows it in that game, `LEGION_HUD=0 %command%` hides it.
- `legion-hud %command%` runs the game with the HUD whatever the switches say,
  and is the way to get it in native OpenGL games.

**Frame limit** (in the Games card) caps the frame rate in every game showing the HUD,
and a running game picks up a change at once. The HUD sits below frame
generation, so the cap counts generated frames too. With VRR, set it a few fps
under the refresh rate (160 on the 165 Hz panel). It's written to `hud.conf` as
`fps_limit`, and "Reset to defaults" on the HUD settings tab leaves it alone.

## Updating

- **Arch package:** run `makepkg -si` again in `packaging/arch`.
- **From a checkout:** run these in the checkout:
  ```sh
  git pull
  sudo ./system-install.sh
  systemctl --user restart kbdlightd
  ```

## Uninstalling (from a checkout)

```sh
systemctl --user disable --now kbdlightd
rm ~/.local/bin/kbdlight ~/.local/bin/kbdlight-gui ~/.local/bin/kbdlightd
rm ~/.config/systemd/user/kbdlightd.service ~/.local/share/applications/legion7a.desktop
sudo rm /etc/udev/rules.d/7[012]-*legion7a*.rules /etc/udev/rules.d/70-kbdlight.rules
sudo rm -r /etc/tuned/profiles/legion-* /etc/sudoers.d/legion7a /usr/local/lib/legion7a
sudo rm -f /etc/polkit-1/rules.d/50-legion7a.rules
sudo rm -f /etc/udev/hwdb.d/90-legion7a-keys.hwdb && sudo systemd-hwdb update
sudo mv /etc/tuned/ppd.conf.orig /etc/tuned/ppd.conf && sudo systemctl restart tuned tuned-ppd
```
