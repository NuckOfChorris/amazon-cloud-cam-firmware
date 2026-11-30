#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Tenth bench change set, on top of apply_bench9.py: the hardware watchdog
stays armed across the jump to Linux.

    python3 apply_bench10.py <dir holding bootable/>

INSTALLED on the test unit on 30 Nov 2026, in uboot_b and then uboot_a, with
the owner's word ("Please write the bootloaders"), after it had been run
from RAM. Writing a build to uboot_a or uboot_b needs the owner's word, each
time.

Why. Amazon's bootloader switches the watchdog off just before it jumps to
the kernel ("If we don't it will be triggered when the kernel enables the
watchdog", arch/mips/lib/bootm.c), and the ninth build kept that. Linux
starts the timer again only when /dev/watchdog is opened, which Android's
watchdogd does about eight seconds after the kernel starts
(drivers/watchdog/ralink_wdt.c in the kernel source: nothing touches the
timer before that). A kernel that hangs in those seconds, or an init that
never gets as far as its services, is restarted by nothing.

Since image bench26 the other half is closed in Linux: an image in which
init runs and our programs do not is restarted by native/guard-init.sh, and
the trial then runs out. This build closes the first seconds.

What it changes:

1. Prompt "boot10 # ".
2. arch/mips/mach-mediatek-apsoc/wdt.c: bench_arm_linux_watchdog(). After
   the watchdog has been switched off as before, it is started afresh the way
   Linux's own driver sets it up, so that nothing changes under the running
   timer when Linux takes it over: one millisecond a tick (the driver's
   SetWdgTimerClock(1000)), and a limit of 60,000 ticks: one minute. Then
   the count is restarted. The timer counts DOWN from its limit (read on the
   running camera, 30 Nov 2026: with the limit at 10,000 and watchdogd
   feeding it every five seconds the count read 8,321), so when Linux's
   driver writes its own limit of 10,000 while our count is still above
   that, nothing fires; watchdogd's first write, a moment after it has
   opened the device, starts the count again from 10,000.
3. arch/mips/lib/bootm.c: calls it after boot_status_complete(true), just
   before the jump.

What follows from it:

- A Linux that has not opened /dev/watchdog within a minute of the jump is
  restarted. For a slot on trial that costs a try (the ninth build's count),
  and the camera goes back to the other image by itself. For a slot that is
  marked successful it means a restart loop until it works, which is what a
  watchdog is.
- Every path to the bootloader's own prompt, recovery and "wait a minute and
  restart" is as in the ninth build: none of them reaches this code.
- Measured on the camera (image bench26): the kernel's driver is there 2.7 s
  after the kernel's first line, init starts the services between 7 and 8 s.
  The minute leaves room for a slow start (a file system check after a power
  cut).

Shown on 30 Nov 2026, all without a write: (a) from the running Linux, with
the registers set as this build sets them and watchdogd started ten seconds
later, the camera stayed up (the hand-over itself); (b) the build started
from RAM by the ninth build: Linux started and stayed up past the minute;
(c) the same with a test image without watchdogd (tools/make_bootimg.py
--no-watchdogd, started with bootm from RAM): the camera was reset 60 s
after the jump and came back through the installed ninth build. Test (c)
was repeated with the build installed in uboot_b: the same. Not shown: a
trial that counts down through such resets (it needs an image that hangs
in a slot).
"""
import sys

root = sys.argv[1] + "/bootable/bootloader/u-boot/mt7628/"


def patch(path, old, new, count=1):
    s = open(root + path).read()
    if s.count(old) != count:
        sys.exit(f"STOP: expected {count} match(es) in {path} for {old[:50]!r}, found {s.count(old)}")
    open(root + path, "w").write(s.replace(old, new))
    print("patched:", path)


# 1. prompt
patch("include/configs/shannon.h", '"boot9 # "', '"boot10 # "')

# 2. the hand-over
patch("arch/mips/mach-mediatek-apsoc/include/mach/wdt.h",
      "void disable_watchdog(void);\n",
      "void disable_watchdog(void);\n"
      "/* BENCH (tenth build): leave the watchdog running for Linux; see wdt.c */\n"
      "void bench_arm_linux_watchdog(void);\n"
      "/* as Linux's own driver sets the timer up: one millisecond a tick */\n"
      "#define BENCH_LINUX_WDT_US_PER_TICK 1000\n"
      "/* how long Linux has to open its watchdog device, in those ticks: one minute */\n"
      "#define BENCH_LINUX_WDT_TICKS 60000\n")
patch("arch/mips/mach-mediatek-apsoc/wdt.c",
      "void disable_watchdog(void)\n",
      "/*\n"
      " * BENCH (tenth build): called just before the jump to Linux, after the\n"
      " * watchdog has been switched off. Starts it afresh with the tick that\n"
      " * Linux's driver uses and a limit of one minute, and restarts the count.\n"
      " * Linux takes it over when its watchdog program opens the device; until\n"
      " * then a kernel or an init that hangs is restarted. See\n"
      " * tools/uboot-build/apply_bench10.py in the project.\n"
      " */\n"
      "void bench_arm_linux_watchdog(void)\n"
      "{\n"
      "\tu32 tglb;\n"
      "\n"
      "\twritel((BENCH_LINUX_WDT_TICKS & WDTREG_VAL_MASK(WDTLMT, WDTLMT)) << WDTLMT_WDTLMT_SHIFT,\n"
      "\t       (volatile u32 *)WDTLMT_REG);\n"
      "\twritel((BENCH_LINUX_WDT_US_PER_TICK << WDTCTL_WDTPRES_SHIFT) | (1 << WDTCTL_WDTEN_SHIFT),\n"
      "\t       (volatile u32 *)WDTCTL_REG);\n"
      "\ttglb = readl((volatile u32 *)TGLB_REG);\n"
      "\ttglb |= 1 << TGLB_WDTRST_SHIFT;\n"
      "\twritel(tglb, (volatile u32 *)TGLB_REG);\n"
      "}\n"
      "\n"
      "void disable_watchdog(void)\n")

# 3. the jump
patch("arch/mips/lib/bootm.c",
      "\tboot_status_complete(true);\n#endif\n",
      "\tboot_status_complete(true);\n"
      "\t/* BENCH (tenth build): and started again for Linux, with a minute to\n"
      "\t * open its own watchdog device (tools/uboot-build/apply_bench10.py) */\n"
      "\tbench_arm_linux_watchdog();\n"
      "#endif\n")
patch("arch/mips/lib/bootm.c",
      "#include <pie_platform_features.h>\n",
      "#include <pie_platform_features.h>\n#include <mach/wdt.h>\n")
print("tenth change set applied")
