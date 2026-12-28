# Linux on the LG V35 ThinQ (judyp)

What went wrong with a mainline kernel on this phone, why, and what fixed it. Most of it applies to other
Snapdragon 845 phones too. Tested on an LM-V350N with [sdm845-mainline](https://gitlab.com/sdm845-mainline/linux)
7.3.7 and Nura 26.12, as a small server.

| Symptom | Cause | Fix |
| --- | --- | --- |
| The phone resets 11 to 14 s after the kernel starts, on 4 boots of 10 | Memory changes owner while the modem runs | [Patch and load order](#resets-at-11-to-14-s) |
| No Wi-Fi until about 55 s, on 2 boots of 30 | The modem's first message is lost | [Load `qrtr_smd` early](#no-wi-fi-until-55-s) |
| The touchscreen never sends an interrupt | The controller keeps its interrupts off after a reset | [Patch](#touchscreen) |
| Touches are reported but land off the screen | The coordinates are packed differently | [Same patch](#touchscreen) |
| A blanked console lights up 10 s after boot | DRM output polling | [`drm_kms_helper.poll=0`](#the-screen-lights-up-by-itself) |
| `systemd-backlight` hangs for 90 s | The panel driver returns a byte count | [Patch](patches/panel-sw43402-brightness-return.patch) |
| 0.85 W when idle | Unused blocks keep the buses at full speed | [Turn them off](#power) |

## Resets at 11 to 14 s

```
qcom-q6v5-mss 4080000.remoteproc: watchdog received: SFR Init: wdog or kernel error suspected
remoteproc remoteproc0: recovering 4080000.remoteproc
qcom-q6v5-mss 4080000.remoteproc: port failed halt
```

Then the phone resets. 4 boots out of 10 died like this on 7.3.7; 7.1-rc1 does it too. The reset clears the
memory, so ramoops is empty. To see the lines above, copy `/dev/kmsg` to the disk with `fdatasync`, as
[`tools/boot-loop.py`](tools/boot-loop.py) does.

`ath10k_snoc` gives the modem its MSA memory with `qcom_scm_assign_mem()`. On SDM845 that call can hang the whole
SoC when the modem is already running.

1. Apply the ath10k patch by OrangeXarot from [linux-perpetua #280](https://github.com/denialwm/linux-perpetua/pull/280).
   It is not in mainline 7.4.
2. Add `qcom,msa-secure-size = <0x4000>;` to the `&wifi` node. The LG firmware asks for this split.
3. Load `ath10k_snoc` before anything starts the modem:
   [`systemd/rmtfs-modem-order.conf`](systemd/rmtfs-modem-order.conf). Without this the patch does nothing.

Result: no reset in 87 boots.

Stopping a running modem (`echo stop > /sys/class/remoteproc/remoteproc*/state`) still resets the phone, with or
without the patch. `rmtfs` does that on SIGTERM, so the same file makes systemd use SIGKILL.

## No Wi-Fi until 55 s

```
[   12.35] remoteproc remoteproc0: remote processor 4080000.remoteproc is now up
[   52.33] qcom-q6v5-mss 4080000.remoteproc: fatal error without message
[   56.60] ath10k_snoc 18800000.wifi: qmi chip_id 0x30214 ...
```

The modem says hello as soon as the QRTR channel opens. When udev loads `qrtr_smd` at that same moment, the message
can arrive before anyone listens, and GLINK drops it. The modem waits 40 seconds, crashes and starts again.

There are two gaps. The one in `qrtr_smd` is closed in 7.4 by
[1e81a249b53c](https://github.com/torvalds/linux/commit/1e81a249b53c). The one in GLINK is still open in 7.4, see
[sdm660-mainline #276](https://github.com/sdm660-mainline/linux/pull/276).

No kernel change is needed: load `qrtr_smd` before the modem starts, or build it in. Then its probe finishes before
the modem gets a buffer to write to. The same systemd file does this.

Result, with 300 ms of delay added to the GLINK gap so that the race is always lost:

| `qrtr_smd` | Wi-Fi |
| --- | --- |
| loaded by udev | missing in 2 boots of 2 |
| loaded before the modem | up in 5 boots of 5, after 12.5 to 14 s |

Without the delay, loaded before the modem: 40 boots of 40 with Wi-Fi.

## Touchscreen

Two things differ from what `stmfts` expects. [`patches/stmfts-lg-v35.patch`](patches/stmfts-lg-v35.patch) handles
both, and no polling is needed.

- **Interrupts.** The driver times out in probe and gpio31 never moves. After power-on and after every system reset
  the controller needs `b6 00 2c 41` to turn its interrupts on.
- **Coordinates.** `event[1]` and `event[2]` hold the high eight bits of x and y, `event[3]` the low four bits of both
  (x in its upper half). Read the usual way, touches are reported, but most of them land outside the screen, so an
  on-screen keyboard shows up and ignores the finger.

The device tree node is in [`sdm845-lg-judyp.dts`](sdm845-lg-judyp.dts).

## The screen lights up by itself

Ten seconds after DRM starts, its output poll reports a hotplug and the console turns the panel on, even if it was
blanked. The panel cannot be unplugged, so `drm_kms_helper.poll=0` on the kernel command line is enough.

To blank the console use `setterm --blank force`. After a write to `/sys/class/graphics/fb0/blank` any key event
lights the panel again, even the release of the power button.

## Power

Whole phone, screen off, Wi-Fi connected with power save, a web server idle:

| | |
| --- | --- |
| 7.1-rc1 from Nura, everything enabled | 0.85 W |
| 7.3.7 with [`sdm845-lg-judyp.dts`](sdm845-lg-judyp.dts) | 0.3 W |
| Stock Android 10, quietest minutes | 0.6 W |

This device tree turns off the GPU, the video codec, IPA and the audio and compute DSPs. The GPU, the codec and
IPA held the interconnects at full speed while waiting for drivers. The effect of each one was not measured alone.

To measure, write `Unknown` to `/sys/class/power_supply/pmi8998-charger/status`: the charger input goes off and
`qcom-battery` shows the real draw. Write `Charging` afterwards.

## Good to know

- Volume up with a cable enters LG's factory mode. Volume down with power opens the factory reset screen.
- The bootloader counts attempts in the partition attributes of `boot_b` and goes back to the other slot at zero.
  Something has to restore the counter after a good boot.
- The V35 needs its own Wi-Fi board file, `/vendor/etc/wifi/<region>/bdwlan.bin` from the stock system.
- With power save on, Wi-Fi dropped every few minutes when idle. One ping to the router every 15 s stopped that.

## Credits

- The panel driver and the first device tree: [rouse2617/lg-v35-linux](https://github.com/rouse2617/lg-v35-linux).
- The ath10k patch: OrangeXarot.
- The hang was first described in [atoll-os/linux-fajita #7](https://github.com/atoll-os/linux-fajita/issues/7).

Investigated with an AI coding agent (Claude); the measurements were taken on the phone. The patches and the device
tree are GPL-2.0, like the kernel.
