#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Fifth bench change set, on top of apply_bench4.py. From the second review
pass of 27 Nov 2026 (docs/reports/2026-11-27-bench4-review.md).

    python3 apply_bench5.py <dir holding bootable/>

The fourth build is safe to run from RAM but must not be written to the
eMMC's uboot_a or to the chip: started "from slot A" it would try Amazon's
boot image at every start, refuse it, and be reset by a watchdog nothing
disarms. These changes make the build behave the same wherever it starts.

1. Prompt "bench5 # ".
2. do_pie_autoboot(): never reads or starts the boot image on the eMMC,
   whatever slot the first-stage loader says it came from. It disarms the
   watchdog and goes to fastboot, as it does when started from the NOR.
3. handle_boot_fail(): clears the first-stage loader's "boot failed" flag
   but does not restart. Amazon's version marks the slot unbootable (blocked
   by the storage switch here) and restarts, which with the switch on is an
   endless loop that never reaches a prompt.
4. run_cli(): always gives the prompt. Amazon's version gives fastboot only
   when the chip reads as protected.
5. bootm: the header command line check treats "-" as "_" (the kernel does)
   and refuses a command line without a terminating NUL.
6. NOR writes below 0x90000 (first-stage loader, key, RPMB reference,
   environment, factory data: none of which has a second copy) stay blocked
   even with "storagewrite on". "storagewrite nor-low" is a separate switch.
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

# 1. prompt
patch("include/configs/shannon.h", '"bench4 # "', '"bench5 # "')

# 2. never autoboot the eMMC image
patch(PIE,
      "\tint booted_from_slot = get_uboot_boot_slot();\n",
      """	int booted_from_slot = get_uboot_boot_slot();

	/*
	 * BENCH: this build never starts the boot image on the eMMC by
	 * itself. Treat every start as a start from the NOR backup: disarm
	 * the watchdog and go to fastboot.
	 */
	if (booted_from_slot != INVALID_BOOT_SLOT_VAL)
		printf("BENCH: started from eMMC slot %d; its boot image is not started\\n",
		       booted_from_slot);
	booted_from_slot = INVALID_BOOT_SLOT_VAL;
""")

# 3. no restart from the boot-failure handler
patch(PIE,
      """		printf("Forcing reboot\\n");
		/* Force a reboot. SPL will re-evaluate the boot slot */
		_machine_restart();
""",
      """		/*
		 * BENCH: no restart. With the slot write blocked, Amazon's
		 * restart here would repeat for ever without a prompt.
		 */
		printf("BENCH: boot failure flag cleared; not restarting\\n");
""")

# 4. always a prompt
patch(PIE,
      """	if ((amzn_target_device_type() == AMZN_ENGINEERING_DEVICE) ||
	    amzn_target_is_unlocked()) {
		cli_loop();
	}
""",
      """	/* BENCH: the prompt does not depend on the chip's protection bits */
	cli_loop();
""")

# 5. command line check
patch("common/bootm.c",
      """				memcpy(cl, hdr->cmdline, ANDR_BOOT_ARGS_SIZE);
				cl[ANDR_BOOT_ARGS_SIZE] = '\\0';
				if (strstr(cl, "pie_nor_spi") || strstr(cl, "mtdparts")) {
""",
      """				char *c;

				if (!memchr(hdr->cmdline, 0, ANDR_BOOT_ARGS_SIZE)) {
					printf("BENCH: REFUSED. The boot image's command line is not terminated.\\n");
					return NULL;
				}
				memcpy(cl, hdr->cmdline, ANDR_BOOT_ARGS_SIZE);
				cl[ANDR_BOOT_ARGS_SIZE] = '\\0';
				/* the kernel reads '-' and '_' in parameter names as the same */
				for (c = cl; *c; c++)
					if (*c == '-')
						*c = '_';
				if (strstr(cl, "pie_nor_spi") || strstr(cl, "mtdparts")) {
""")

# 6. second switch for the low part of the NOR
patch("include/bench_guard.h",
      "int bench_write_blocked(const char *what);\n",
      "int bench_write_blocked(const char *what);\nint bench_nor_low_blocked(unsigned int offset);\n")
patch("include/bench_guard.h",
      "static inline int bench_write_blocked(const char *what) { return 0; }\n",
      "static inline int bench_write_blocked(const char *what) { return 0; }\n"
      "static inline int bench_nor_low_blocked(unsigned int offset) { return 0; }\n")
patch("drivers/mtd/spi/spi_flash.c",
      """	if (bench_write_blocked("NOR flash erase"))
		return -EPERM;
""",
      """	if (bench_write_blocked("NOR flash erase"))
		return -EPERM;
	if (bench_nor_low_blocked(offset))
		return -EPERM;
""")
patch("drivers/mtd/spi/spi_flash.c",
      """	if (bench_write_blocked("NOR flash program"))
		return -EPERM;
""",
      """	if (bench_write_blocked("NOR flash program"))
		return -EPERM;
	if (bench_nor_low_blocked(offset))
		return -EPERM;
""")
patch(PIE,
      """static int do_storagewrite(cmd_tbl_t *cmdtp, int flag, int argc,
			   char * const argv[])
{
	if (argc == 2 && !strcmp(argv[1], "on"))
		bench_storage_write_ok = 1;
	else if (argc == 2 && !strcmp(argv[1], "off"))
		bench_storage_write_ok = 0;
	printf("eMMC and NOR writes: %s\\n",
	       bench_storage_write_ok ? "ALLOWED" : "blocked");
	return 0;
}
""",
      """static int bench_nor_low_ok;

/*
 * Everything below the backup U-Boot in the NOR (first-stage loader, key,
 * RPMB reference, environment, factory data) exists once only.
 */
int bench_nor_low_blocked(unsigned int offset)
{
	if (offset >= NOR_SPI_UBOOT_OFFSET || bench_nor_low_ok)
		return 0;
	printf("BLOCKED NOR write at 0x%x: below 0x%x nothing has a second copy "
	       "(\\"storagewrite nor-low\\" allows it)\\n",
	       offset, NOR_SPI_UBOOT_OFFSET);
	return 1;
}

static int do_storagewrite(cmd_tbl_t *cmdtp, int flag, int argc,
			   char * const argv[])
{
	if (argc == 2 && !strcmp(argv[1], "on")) {
		bench_storage_write_ok = 1;
	} else if (argc == 2 && !strcmp(argv[1], "nor-low")) {
		bench_storage_write_ok = 1;
		bench_nor_low_ok = 1;
	} else if (argc == 2 && !strcmp(argv[1], "off")) {
		bench_storage_write_ok = 0;
		bench_nor_low_ok = 0;
	}
	printf("eMMC writes and NOR writes from 0x%x up: %s\\n",
	       NOR_SPI_UBOOT_OFFSET,
	       bench_storage_write_ok ? "ALLOWED" : "blocked");
	printf("NOR writes below 0x%x: %s\\n", NOR_SPI_UBOOT_OFFSET,
	       bench_nor_low_ok ? "ALLOWED" : "blocked");
	return 0;
}
""")
patch(PIE,
      '''	"allow or block eMMC and NOR flash writes (blocked at every start)",
	"on|off"''',
      '''	"allow or block eMMC and NOR flash writes (blocked at every start)",
	"on|off|nor-low"''')
