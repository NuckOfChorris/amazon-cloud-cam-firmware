#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Eighth bench change set, on top of apply_bench7.py. From the review of the
seventh build (docs/reports/2026-11-28-bench7.md); all of it is in the path
that starts Linux from the eMMC.

    python3 apply_bench8.py <dir holding bootable/>

1. Prompt "bench8 # ".
2. If the first-stage loader's counter says the previous start from this
   slot did not finish (count 2 or more), go to recovery instead of trying
   again. One failure in the image read or in bootm then costs one restart,
   and the next start waits in recovery. Without this, three such failures
   make the loader give up on the slot and fall to the NOR copy.
3. The eMMC main area is selected explicitly before the boot partition is
   read (it was only selected as a side effect of earlier start-up code).
4. The header must be exactly what tools/make_bootimg.py writes: page size
   4096, no second stage, kernel address 0x80b00000, sizes that add up, and
   at most 12 MiB in all (the read runs between two watchdog kicks).
5. The image is checked against the SHA-1 in its header (kernel and ramdisk)
   before bootm. A boot image damaged behind an intact header is not started.

Not done, on purpose: a specific key to stop the autoboot count (finding 3).
U-Boot's keyed mode switches Ctrl-C off while do_pie_autoboot() runs, and
Ctrl-C is how recovery gets from fastboot to the prompt.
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

patch("include/configs/shannon.h", '"bench7 # "', '"bench8 # "')
patch(PIE, "#include <android_image.h>\n", "#include <android_image.h>\n#include <u-boot/sha1.h>\n")

# 5. the checksum helper, in front of do_pie_autoboot()
patch(PIE,
      """/*
 * BENCH: replaces Amazon's do_pie_autoboot().
""",
      """/*
 * BENCH: the header's id field holds, as mkbootimg writes it, the SHA-1 of
 * kernel, kernel size, ramdisk, ramdisk size, second stage (none), its size.
 */
static int bench_image_id_ok(const struct andr_img_hdr *hdr)
{
	const unsigned char *kernel = (const unsigned char *)hdr + hdr->page_size;
	const unsigned char *ramdisk = kernel + ALIGN(hdr->kernel_size, hdr->page_size);
	unsigned char digest[20];
	sha1_context ctx;
	u32 len;

	sha1_starts(&ctx);
	sha1_update(&ctx, kernel, hdr->kernel_size);
	len = cpu_to_le32(hdr->kernel_size);
	sha1_update(&ctx, (const unsigned char *)&len, 4);
	sha1_update(&ctx, ramdisk, hdr->ramdisk_size);
	len = cpu_to_le32(hdr->ramdisk_size);
	sha1_update(&ctx, (const unsigned char *)&len, 4);
	len = 0;
	sha1_update(&ctx, (const unsigned char *)&len, 4);
	sha1_finish(&ctx, digest);
	return memcmp(digest, hdr->id, sizeof(digest)) == 0;
}

/*
 * BENCH: replaces Amazon's do_pie_autoboot().
""")

# 2. and 3. the counter, and the main area
patch(PIE,
      """	boot_status_waypoint();
	mmc_block = get_pie_boot_partition_base(active_slot);
	if (!mmc_block) {
		bench_recovery("no boot partition found for the active slot");
		return 0;
	}
""",
      """	/*
	 * The first-stage loader counts starts from this slot; the count is
	 * cleared when a start reaches recovery or jumps to Linux. Two or
	 * more means the last one did neither: do not try the same again.
	 */
	failed_starts = TS2_UBOOT_GET_VAL(readl((volatile u32 *)TESTSTAT2_REG), COUNT);
	if (failed_starts >= 2) {
		printf("BENCH: the loader counts %d starts in a row from this slot\\n",
		       failed_starts);
		bench_recovery("the previous start did not finish: recovery");
		return 0;
	}

	boot_status_waypoint();
	if (blk_select_hwpart_devnum(IF_TYPE_MMC, 0, 0)) {
		bench_recovery("cannot select the eMMC main area");
		return 0;
	}
	mmc_block = get_pie_boot_partition_base(active_slot);
	if (!mmc_block) {
		bench_recovery("no boot partition found for the active slot");
		return 0;
	}
""")
patch(PIE, "\tlbaint_t mmc_block, image_blocks;\n\tint image_size;\n",
      "\tlbaint_t mmc_block, image_blocks;\n\tint image_size, failed_starts;\n")

# 4. header fields and size
patch(PIE,
      """	if (image_size < (1 << 20) || image_size > CONFIG_SYS_BOOTM_LEN) {
		printf("BENCH: boot image size %d\\n", image_size);
		bench_recovery("the boot image has an implausible size");
		return 0;
	}
""",
      """	if (hdr->page_size != 4096 || hdr->second_size != 0 ||
	    hdr->kernel_addr != 0x80b00000 ||
	    hdr->kernel_size == 0 || hdr->ramdisk_size == 0 ||
	    hdr->kernel_size > (8 << 20) || hdr->ramdisk_size > (8 << 20) ||
	    image_size != (int)(4096 + ALIGN(hdr->kernel_size, 4096) +
				ALIGN(hdr->ramdisk_size, 4096) +
				CONFIG_SECURE_BOOT_SIGNATURE_SIZE) ||
	    image_size < (1 << 20) || image_size > (12 << 20)) {
		printf("BENCH: boot image size %d, page %u, kernel %u at 0x%x, ramdisk %u, second %u\\n",
		       image_size, hdr->page_size, hdr->kernel_size, hdr->kernel_addr,
		       hdr->ramdisk_size, hdr->second_size);
		bench_recovery("the boot image header is not as our tool writes it");
		return 0;
	}
""")

# 5. checksum before bootm
patch(PIE,
      """	/* Amazon's thermal check: may delay the start when the board is hot */
""",
      """	if (!bench_image_id_ok(hdr)) {
		bench_recovery("the boot image does not match the checksum in its header (damaged?)");
		return 0;
	}
	/* Amazon's thermal check: may delay the start when the board is hot */
""")
