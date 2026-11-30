#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Fourth bench change set, on top of apply_bench3.py. From the independent
review of 27 Nov 2026 (docs/reports/2026-11-27-bench4-review.md).

    python3 apply_bench4.py <dir holding bootable/>

1. Prompt "bench4 # ". The builds before this one all show
   "pie-mipsel-uboot # ", and only this line of builds refuses Amazon's boot
   image and hands the NOR to Linux read-only. The prompt now says which one
   is running.
2. bootm.c: also refuse a boot image whose header command line contains
   "pie_nor_spi" or "mtdparts". The header's text is appended after U-Boot's
   own arguments and the last value wins, so either would undo the read-only
   NOR for the kernel.
3. spi_flash.c: no status register write when the chip is probed. Amazon's
   code sends "write status register = 0" on every probe (twice per start).
   On the stock chip that was refused by the hardware lock; on this unlocked
   chip it executes, a non-volatile write right after power-up for nothing.
   Also macronix_unlock() now goes through the storage switch.
4. cmd/mmc.c: the eMMC configuration commands (hwpartition set/complete,
   bootbus, bootpart-resize, partconf with arguments, rst-function) go
   through the storage switch. Some of them are one-time.
5. pie.c: androidboot.unlocked_kernel=true. Amazon's init and adbd read it
   to allow root adb; this bootloader only starts our own images.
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
patch("include/configs/shannon.h",
      '#define CONFIG_SYS_PROMPT\t\tPLAT_NAME "-mipsel-uboot # "',
      '#define CONFIG_SYS_PROMPT\t\t"bench4 # "')

# 2. header command line must not override the NOR arguments
patch("common/bootm.c",
      """			printf("BENCH: boot image \\"%.16s\\" is not signed by Amazon: starting it\\n",
""",
      """			{
				static char cl[ANDR_BOOT_ARGS_SIZE + 1];

				memcpy(cl, hdr->cmdline, ANDR_BOOT_ARGS_SIZE);
				cl[ANDR_BOOT_ARGS_SIZE] = '\\0';
				if (strstr(cl, "pie_nor_spi") || strstr(cl, "mtdparts")) {
					printf("BENCH: REFUSED. The boot image's command line sets NOR partitions.\\n");
					return NULL;
				}
			}
			printf("BENCH: boot image \\"%.16s\\" is not signed by Amazon: starting it\\n",
""")

# 3. no status register write at probe; unlock goes through the switch
patch("drivers/mtd/spi/spi_flash.c",
      """	/* Flash powers up read-only, so clear BP# bits */
	if (idcode[0] == SPI_FLASH_CFI_MFR_ATMEL ||
	    idcode[0] == SPI_FLASH_CFI_MFR_MACRONIX ||
	    idcode[0] == SPI_FLASH_CFI_MFR_SST)
		write_sr(flash, 0);
""",
      """	/*
	 * BENCH: Amazon's code cleared the block-protect bits here on every
	 * probe with a status register write. Not done: it is a non-volatile
	 * write straight after power-up, and on the unlocked chip it executes.
	 */
	{
		u8 sr = 0;

		if (read_sr(flash, &sr) == 0 && (sr & 0xfc))
			printf("BENCH: NOR status register is 0x%02x at probe, left alone\\n", sr);
	}
""")
patch("drivers/mtd/spi/spi_flash.c",
      """static int macronix_unlock(struct spi_flash *flash, u32 ofs, size_t len)
{
""",
      """static int macronix_unlock(struct spi_flash *flash, u32 ofs, size_t len)
{
	if (bench_write_blocked("NOR flash status register write"))
		return -EPERM;
""")

# 4. eMMC configuration commands
patch("cmd/mmc.c", "#include <mmc.h>\n", "#include <mmc.h>\n#include <bench_guard.h>\n")
G = '\tif (bench_write_blocked("eMMC configuration write"))\n\t\treturn CMD_RET_FAILURE;\n'
patch("cmd/mmc.c",
      "\tif (!mmc_hwpart_config(mmc, &pconf, mode)) {\n",
      '\tif (mode != MMC_HWPART_CONF_CHECK &&\n\t    bench_write_blocked("eMMC configuration write"))\n\t\treturn CMD_RET_FAILURE;\n'
      "\tif (!mmc_hwpart_config(mmc, &pconf, mode)) {\n")
patch("cmd/mmc.c",
      "\treturn mmc_set_boot_bus_width(mmc, width, reset, mode);\n",
      G + "\treturn mmc_set_boot_bus_width(mmc, width, reset, mode);\n")
patch("cmd/mmc.c",
      "\tif (mmc_boot_partition_size_change(mmc, bootsize, rpmbsize)) {\n",
      G + "\tif (mmc_boot_partition_size_change(mmc, bootsize, rpmbsize)) {\n")
patch("cmd/mmc.c",
      "\treturn mmc_set_part_conf(mmc, ack, part_num, access);\n",
      G + "\treturn mmc_set_part_conf(mmc, ack, part_num, access);\n")
patch("cmd/mmc.c",
      "\treturn mmc_set_rst_n_function(mmc, enable);\n",
      G + "\treturn mmc_set_rst_n_function(mmc, enable);\n")

# 5. unlocked kernel flag for Amazon's init and adbd
patch("board/mediatek/mt76x8/pie.c",
      'append_bootargs("androidboot.unlocked_kernel=false");',
      'append_bootargs("androidboot.unlocked_kernel=true"); /* BENCH */', count=2)
