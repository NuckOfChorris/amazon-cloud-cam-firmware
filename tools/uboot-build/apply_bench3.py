#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Third bench change set, on top of apply_bench.py and -fno-store-merging.

    python3 apply_bench3.py <dir holding bootable/>

Purpose: let the bench U-Boot start a boot image of our own from RAM, and make
it impossible for that Linux, or for a slip at the prompt, to rewrite the NOR
chip. Background: docs/reports/2026-11-27-firmware-survey.md, last section.

1. common/bootm.c: the Android boot image signature check is inverted.
   Amazon's check accepts only images signed by Amazon. Ours REFUSES an image
   that verifies as Amazon-signed (its ramdisk runs update_uboot, which copies
   the eMMC U-Boot over the backup U-Boot in the NOR). It also refuses any
   image whose header name field does not start with "bench" (Amazon leaves
   it empty), so the refusal does not rest on the signature code alone.
2. board/mediatek/mt76x8/pie.c: the kernel is always told that the whole NOR
   chip is write-protected (pie_nor_spi.size=0x100000,0x0,0x100000). Amazon's
   kernel driver (drivers/mtd/ralink/ralink_bbu_spi.c, add_pie_mtd_partitions)
   then registers every MTD partition, and the "ALL" device, without
   MTD_WRITEABLE: read-only in Linux.
"""
import sys

root = sys.argv[1] + "/bootable/bootloader/u-boot/mt7628/"


def patch(path, old, new):
    s = open(root + path).read()
    if new in s:
        print("already applied:", path)
        return
    if s.count(old) != 1:
        sys.exit(f"STOP: expected exactly one match in {path}, found {s.count(old)}")
    open(root + path, "w").write(s.replace(old, new))
    print("patched:", path)


patch("common/bootm.c",
      """			if (!(amzn_image_verify_safe(buf, boot_image_signature,
						     boot_image_size, 0) &
				(AMZN_IMAGE_SIGNED |
				 AMZN_IMAGE_DEVSIGNED_UNLOCKED |
				 AMZN_IMAGE_DEVSIGNED_ENG)))
				return NULL;
""",
      """			/*
			 * BENCH: the check is inverted. An image signed by
			 * Amazon is their stock boot image; its ramdisk runs
			 * update_uboot, which would copy the eMMC U-Boot over
			 * the backup U-Boot in the unprotected NOR. Refuse it.
			 * An image that is not signed by Amazon is ours.
			 */
			if (amzn_image_verify_safe(buf, boot_image_signature,
						   boot_image_size, 0) &
				(AMZN_IMAGE_SIGNED |
				 AMZN_IMAGE_DEVSIGNED |
				 AMZN_IMAGE_DEVSIGNED_UNLOCKED |
				 AMZN_IMAGE_DEVSIGNED_ENG)) {
				printf("BENCH: REFUSED. This is a boot image signed by Amazon.\\n"
				       "Its ramdisk would rewrite the bootloader in the NOR chip.\\n");
				return NULL;
			}
			/*
			 * Second test, independent of the signature code: our
			 * images carry "bench" in the header's name field,
			 * which Amazon leaves empty.
			 */
			if (strncmp((const char *)hdr->name, "bench", 5) != 0) {
				printf("BENCH: REFUSED. The boot image header is not marked \\"bench\\".\\n");
				return NULL;
			}
			printf("BENCH: boot image \\"%.16s\\" is not signed by Amazon: starting it\\n",
			       (const char *)hdr->name);
""")

patch("board/mediatek/mt76x8/pie.c",
      """	{
		struct spi_flash *flash = get_flash();

		if (flash && flash->lock_size) {
			static const char paramformat[] =
				NOR_SPI_PARAM "size=0x%x,0x%x,0x%x";

			/* Each %x may be replaced by 8 chars
			 * so 6 extra each */
			static const size_t bufsize =
				sizeof(paramformat) + 6 + 6 + 6;
			char parambuf[bufsize];

			u32 lock_base, lock_size;
			flash->lock_size(flash, &lock_base, &lock_size);

			snprintf(parambuf, bufsize, paramformat,
				 flash->size, lock_base, lock_size);
			append_bootargs(parambuf);
		} else {
			printf("NOR-SPI lock status not available\\n");
			static const char paramname[] = NOR_SPI_PARAM "size=0x";
			static const size_t bufsize = sizeof(paramname) + 8;
			char parambuf[bufsize];
			snprintf(parambuf, bufsize, "%s%x",
				 paramname, NOR_SPI_SIZE);
			append_bootargs(parambuf);
		}
	}
""",
      """	{
		/*
		 * BENCH: always tell the kernel that the whole chip is
		 * write-protected, whatever the chip's status register says.
		 * add_pie_mtd_partitions() in Amazon's kernel then registers
		 * every partition, and "ALL", without MTD_WRITEABLE.
		 */
		static const char paramformat[] =
			NOR_SPI_PARAM "size=0x%x,0x%x,0x%x";
		char parambuf[sizeof(paramformat) + 6 + 6 + 6];

		snprintf(parambuf, sizeof(parambuf), paramformat,
			 NOR_SPI_SIZE, 0, NOR_SPI_SIZE);
		append_bootargs(parambuf);
		printf("BENCH: NOR chip is passed to the kernel as read-only\\n");
	}
""")
