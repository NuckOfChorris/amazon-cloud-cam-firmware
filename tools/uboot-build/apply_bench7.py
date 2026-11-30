#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Seventh bench change set, on top of apply_bench6.py: the build that is
meant to live on the eMMC (uboot_a) and, later, on the NOR chip.

    python3 apply_bench7.py <dir holding bootable/>

The sixth build never starts Linux by itself. This one does, under these
rules (do_pie_autoboot() is replaced as a whole):

  started from the NOR backup   recovery: watchdog off, fastboot, Ctrl-C for
  (also when the reset button   the prompt. Nothing on the eMMC is started.
  is held at power-up, or the   This is Amazon's own behaviour for the NOR
  eMMC copy failed)             copy and it is the way back in.

  started from the active       read the first block of that slot's boot
  eMMC slot                     partition; go on only if it is an Android
                                boot image whose header name starts with
                                "bench" (Amazon's has an empty name); read
                                the rest; bootm, which applies all its own
                                refusals again (Amazon-signed, not "bench",
                                NOR arguments in the command line).

  anything else, any failure    watchdog off, fastboot. The function never
                                returns with the watchdog armed, and never
                                restarts the camera.

Other changes:
  - Prompt "bench7 # ".
  - eMMC block writes and erases are refused outright when a boot area (or
    any hardware area other than the main one) is selected: boot area 1 is
    the identity store, and block numbers mean something else there.
  - winbond_lock() refuses like macronix_lock() (not reachable on this chip;
    from the fourth review pass).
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

patch("include/configs/shannon.h", '"bench6 # "', '"bench7 # "')

# ---- do_pie_autoboot, replaced whole
s = open(root + PIE).read()
a = s.index("int do_pie_autoboot(void)\n{")
end_marker = """exit_error:
	printf("%s: Failed to autoboot kernel (%d)\\n", __FUNCTION__, ret);
	if (ret == 0)
		ret = -1;
	return ret;
}
"""
b = s.index(end_marker, a) + len(end_marker)
new_fn = r'''/*
 * BENCH: recovery. Watchdog off, then fastboot (Ctrl-C there gives the
 * prompt). Every way out of do_pie_autoboot() that does not start Linux
 * comes through here, so it never returns with the watchdog armed.
 */
static void bench_recovery(const char *why)
{
	boot_status_complete(true);
	printf("BENCH: %s\n", why);
	printf("Booting to fastboot\n");
	run_command_list(fastboot_cmd, -1, 0);
}

/*
 * BENCH: replaces Amazon's do_pie_autoboot().
 *
 * Started from the NOR backup: recovery, nothing on the eMMC is started.
 * Started from the active eMMC slot: start the boot image in that slot,
 * but only one of ours. Anything else, or any failure: recovery.
 */
int do_pie_autoboot(void)
{
	static const uint32_t mmc_blk_shift = 9;
	static const uint32_t mmc_blk_size = (1 << mmc_blk_shift);
	static char scratch_ram_str[9] = {0};
	static char *argv[1];
	const struct andr_img_hdr *hdr =
		(const struct andr_img_hdr *)CONFIG_SYS_LOAD_ADDR;
	int active_slot = ufbl_get_active_slot();
	int booted_from_slot = get_uboot_boot_slot();
	lbaint_t mmc_block, image_blocks;
	int image_size;

	if (!ethinit) {
		bench_recovery("Ethernet did not initialise: recovery");
		return 0;
	}
	if (booted_from_slot == INVALID_BOOT_SLOT_VAL) {
		bench_recovery("started from the NOR backup: recovery, nothing on the eMMC is started");
		return 0;
	}
	if (active_slot < 0 || booted_from_slot != active_slot) {
		printf("BENCH: started from slot %d, active slot is %d\n",
		       booted_from_slot, active_slot);
		bench_recovery("not started from the active slot: recovery");
		return 0;
	}

	boot_status_waypoint();
	mmc_block = get_pie_boot_partition_base(active_slot);
	if (!mmc_block) {
		bench_recovery("no boot partition found for the active slot");
		return 0;
	}
	/* The header first, and nothing more unless it is one of ours */
	if (read_mmc(CONFIG_SYS_LOAD_ADDR, mmc_block, 1)) {
		bench_recovery("cannot read the boot partition");
		return 0;
	}
	if (memcmp(hdr->magic, ANDR_BOOT_MAGIC, ANDR_BOOT_MAGIC_SIZE) != 0 ||
	    strncmp((const char *)hdr->name, "bench", 5) != 0) {
		bench_recovery("the boot image in this slot is not marked \"bench\": not read, not started");
		return 0;
	}
	/* Size from the header: image plus the signature area behind it */
	image_size = pre_bootm_get_image_info(NULL, 0, 0, NULL);
	if (image_size < (1 << 20) || image_size > CONFIG_SYS_BOOTM_LEN) {
		printf("BENCH: boot image size %d\n", image_size);
		bench_recovery("the boot image has an implausible size");
		return 0;
	}
	image_blocks = ((lbaint_t)image_size + (mmc_blk_size - 1)) >> mmc_blk_shift;
	if (read_mmc(CONFIG_SYS_LOAD_ADDR + mmc_blk_size, mmc_block + 1, image_blocks - 1)) {
		bench_recovery("cannot read the boot image");
		return 0;
	}
	/* Amazon's thermal check: may delay the start when the board is hot */
	pie_thermal_check();
	snprintf(scratch_ram_str, sizeof(scratch_ram_str), "%08x", CONFIG_SYS_LOAD_ADDR);
	argv[0] = scratch_ram_str;
	boot_status_waypoint();
	printf("BENCH: starting the boot image \"%.16s\" from slot %d\n",
	       (const char *)hdr->name, active_slot);
	do_bootm_states(NULL, 0, 1, argv,
			BOOTM_STATE_START | BOOTM_STATE_FINDOS |
			BOOTM_STATE_FINDOTHER | BOOTM_STATE_LOADOS |
			BOOTM_STATE_OS_CMDLINE | BOOTM_STATE_OS_PREP |
			BOOTM_STATE_OS_FAKE_GO | BOOTM_STATE_OS_GO,
			&images, 1);
	/* Only reached when the image was refused or did not start */
	bench_recovery("the boot image was refused or did not start");
	return 0;
}
'''
s = s[:a] + new_fn + s[b:]
if "#include <android_image.h>" not in s:
    s = s.replace("#include <bootm.h>\n", "#include <bootm.h>\n#include <android_image.h>\n", 1)
open(root + PIE, "w").write(s)
print("patched:", PIE, "(do_pie_autoboot replaced)")

# ---- eMMC: no block writes outside the main area
for what, ret in (("eMMC erase", "1"), ("eMMC write", "0")):
    patch("drivers/mmc/mmc_write.c",
          f'\tif (bench_write_blocked("{what}"))\n\t\treturn {ret};\n',
          f'\tif (bench_write_blocked("{what}"))\n\t\treturn {ret};\n'
          f'\tif (mmc_get_blk_desc(mmc)->hwpart != 0) {{\n'
          f'\t\tprintf("BLOCKED {what}: hardware area %d is selected; this build only writes the main area\\n",\n'
          f'\t\t       mmc_get_blk_desc(mmc)->hwpart);\n'
          f'\t\treturn {ret};\n\t}}\n')

# ---- the other chip maker's lock routine
patch(SF,
      "static int winbond_lock(struct spi_flash *flash, u32 ofs, size_t len)\n{\n",
      "static int winbond_lock(struct spi_flash *flash, u32 ofs, size_t len)\n{\n"
      '\tprintf("BLOCKED NOR flash write protection: this build never sets it\\n");\n'
      "\treturn -EPERM;\n")
