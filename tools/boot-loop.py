#!/usr/bin/env python3
"""Reboot N times and keep the kernel log of every boot.

Run at boot from a systemd unit that is WantedBy=sysinit.target. The log goes from /dev/kmsg straight to
the disk with fdatasync: when the SoC hangs, the reset clears the memory, and neither the journal nor
ramoops has the last seconds. A log without "ok" or "no Wi-Fi" in its last line is a boot that died.
The loop stops at the first boot without Wi-Fi, so that the phone can be examined in that state.
"""
import os, select, subprocess, threading, time

N, DIR = 40, '/var/lib/boot-loop/'
AFTER = []  # a command to run after a good boot, for bootloaders that count attempts
os.makedirs(DIR, exist_ok=True)
n = len(os.listdir(DIR)) + 1
log = os.open(f'{DIR}{n:03}.log', os.O_CREAT | os.O_WRONLY | os.O_APPEND)
kmsg = os.open('/dev/kmsg', os.O_RDONLY | os.O_NONBLOCK)
wifi = threading.Event()


def uptime():
    return float(open('/proc/uptime').read().split()[0])


def pump():
    while True:
        select.select([kmsg], [], [], 1)
        lines = b''
        try:
            while True:
                line = os.read(kmsg, 8192).split(b'\n')[0]
                if b'qmi chip_id' in line:
                    wifi.set()
                lines += line + b'\n'
        except BlockingIOError:
            pass
        except OSError:
            continue
        if lines:
            os.write(log, lines)
            os.fdatasync(log)


threading.Thread(target=pump, daemon=True).start()
ok = wifi.wait(40 - uptime())
time.sleep(max(1, 21 - uptime()))
os.write(log, b'ok\n' if ok else b'no Wi-Fi\n')
os.fsync(log)
if AFTER:
    subprocess.run(AFTER)
if ok and n < N:
    subprocess.run(['systemctl', 'reboot'])
