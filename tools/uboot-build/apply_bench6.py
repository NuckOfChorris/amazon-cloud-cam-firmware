#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Sixth bench change set, on top of apply_bench5.py. Hardening from the third
review pass of 27 Nov 2026; none of it changes how the build behaves when it
is simply run from RAM.

    python3 apply_bench6.py <dir holding bootable/>

1. Prompt "bench6 # ".
2. The low-NOR guard also looks at the end of the range: a NOR erase or
   program that would run past the end of the 1 MB chip is refused (it could
   wrap to address 0).
3. Setting the NOR write protection is refused always, with no switch. On
   this board WP# is grounded, so a lock could not be undone without taking
   the chip off; it is the one irreversible NOR operation.
4. "storagewrite on" closes the low-NOR switch again.
5. do_pie_autoboot() returns straight after fastboot in the usual case. The
   code that reads the eMMC boot image is still compiled in but only
   reachable if the slot lookup returned 3, which it never does.
"""
import sys

root = sys.argv[1] + "/bootable/bootloader/u-boot/mt7628/"


def patch(path, old, new, count=1):
    s = open(root + path).read()
    if s.count(old) != count:
        sys.exit(f"STOP: expected {count} match(es) in {path} for {old[:50]!r}, found {s.count(old)}")
    open(root + path, "w").write(s.replace(old, new))
    print("patched:", path)


PIE = "board/mediatek/mt76x8/pie.c"
SF = "drivers/mtd/spi/spi_flash.c"

# 1. prompt
patch("include/configs/shannon.h", '"bench5 # "', '"bench6 # "')

# 2. range, not only the start
patch("include/bench_guard.h",
      "int bench_nor_low_blocked(unsigned int offset);\n",
      "int bench_nor_low_blocked(unsigned int offset, unsigned int len);\n")
patch("include/bench_guard.h",
      "static inline int bench_nor_low_blocked(unsigned int offset) { return 0; }\n",
      "static inline int bench_nor_low_blocked(unsigned int offset, unsigned int len) { return 0; }\n")
patch(SF, "\tif (bench_nor_low_blocked(offset))\n", "\tif (bench_nor_low_blocked(offset, len))\n", count=2)
patch(PIE,
      """int bench_nor_low_blocked(unsigned int offset)
{
	if (offset >= NOR_SPI_UBOOT_OFFSET || bench_nor_low_ok)
		return 0;
""",
      """int bench_nor_low_blocked(unsigned int offset, unsigned int len)
{
	/* never past the end of the chip: the address could wrap to 0 */
	if (offset >= NOR_SPI_SIZE || len > NOR_SPI_SIZE - offset) {
		printf("BLOCKED NOR write at 0x%x, length 0x%x: past the end of the chip\\n",
		       offset, len);
		return 1;
	}
	if (offset >= NOR_SPI_UBOOT_OFFSET || bench_nor_low_ok)
		return 0;
""")

# 3. no write protection, ever
patch(SF,
      """	if (bench_write_blocked("NOR flash write protection"))
		return -EPERM;
""",
      """	/*
	 * BENCH: never. WP# is grounded on this board, so a lock set here
	 * could only be undone with the chip off the board.
	 */
	printf("BLOCKED NOR flash write protection: this build never sets it\\n");
	return -EPERM;
""")

# 4. "on" closes the low switch
patch(PIE,
      """	if (argc == 2 && !strcmp(argv[1], "on")) {
		bench_storage_write_ok = 1;
	} else if""",
      """	if (argc == 2 && !strcmp(argv[1], "on")) {
		bench_storage_write_ok = 1;
		bench_nor_low_ok = 0;
	} else if""")

# 5. explicit early return
patch(PIE,
      """	if (booted_from_slot != INVALID_BOOT_SLOT_VAL)
		printf("BENCH: started from eMMC slot %d; its boot image is not started\\n",
		       booted_from_slot);
	booted_from_slot = INVALID_BOOT_SLOT_VAL;
""",
      """	if (booted_from_slot != INVALID_BOOT_SLOT_VAL)
		printf("BENCH: started from eMMC slot %d; its boot image is not started\\n",
		       booted_from_slot);
	booted_from_slot = INVALID_BOOT_SLOT_VAL;
	if (active_slot >= 0 && ethinit) {
		/* the usual case, spelled out so nothing below is relied on */
		boot_status_complete(true);
		printf("Booting to fastboot\\n");
		run_command_list(fastboot_cmd, -1, 0);
		return 0;
	}
""")
