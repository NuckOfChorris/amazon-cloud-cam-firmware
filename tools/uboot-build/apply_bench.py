#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Apply the bench-build changes to Amazon's U-Boot tree (run on the build
machine, from the directory that holds bootable/). Each edit must match
exactly once or the script stops."""
import pathlib
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
UB = root / "bootable/bootloader/u-boot/mt7628"
UFBL = root / "bootable/bootloader/ufbl-features"


def edit(path, old, new, count=1):
    p = pathlib.Path(path)
    s = p.read_text()
    if new in s and old not in s.replace(new, ""):
        print("already applied:", p.name, "/", old.strip().splitlines()[0][:50])
        return
    n = s.count(old)
    if n != count:
        sys.exit(f"STOP: {p}: expected {count} match(es), found {n}, for: {old[:70]!r}")
    p.write_text(s.replace(old, new))
    print("edited:", p.relative_to(root))


# 1. Guard header.
(UB / "include/bench_guard.h").write_text('''/*
 * Bench build only (not Amazon's): storage is read-only unless switched on
 * from the command line with "storagewrite on".
 */
#ifndef _BENCH_GUARD_H
#define _BENCH_GUARD_H

#ifndef CONFIG_SPL_BUILD
extern int bench_storage_write_ok;
int bench_write_blocked(const char *what);
#else
static inline int bench_write_blocked(const char *what) { return 0; }
#endif

#endif
''')
print("wrote: include/bench_guard.h")

# 2. eMMC block erase and write.
f = UB / "drivers/mmc/mmc_write.c"
edit(f, '#include "mmc_private.h"\n', '#include "mmc_private.h"\n#include <bench_guard.h>\n')
edit(f, '''	struct mmc_cmd cmd;
	ulong end;
	int err, start_cmd, end_cmd;

''', '''	struct mmc_cmd cmd;
	ulong end;
	int err, start_cmd, end_cmd;

	if (bench_write_blocked("eMMC erase"))
		return 1;

''')
edit(f, '''	struct mmc_cmd cmd;
	struct mmc_data data;
	int timeout = 1000;

	if ((start + blkcnt) > mmc_get_blk_desc(mmc)->lba) {''', '''	struct mmc_cmd cmd;
	struct mmc_data data;
	int timeout = 1000;

	if (bench_write_blocked("eMMC write"))
		return 0;

	if ((start + blkcnt) > mmc_get_blk_desc(mmc)->lba) {''')

# 3. eMMC replay-protected block: key programming and writes.
f = UB / "drivers/mmc/rpmb.c"
edit(f, '#include "mmc_private.h"\n', '#include "mmc_private.h"\n#include <bench_guard.h>\n')
edit(f, '''int mmc_rpmb_set_key(struct mmc *mmc, void *key)
{
	ALLOC_CACHE_ALIGN_BUFFER(struct s_rpmb, rpmb_frame, 1);
''', '''int mmc_rpmb_set_key(struct mmc *mmc, void *key)
{
	ALLOC_CACHE_ALIGN_BUFFER(struct s_rpmb, rpmb_frame, 1);

	if (bench_write_blocked("eMMC RPMB key programming"))
		return -1;
''')
edit(f, '''	ALLOC_CACHE_ALIGN_BUFFER(struct s_rpmb, rpmb_frame, 1);
	unsigned long wcount;
	int i;

''', '''	ALLOC_CACHE_ALIGN_BUFFER(struct s_rpmb, rpmb_frame, 1);
	unsigned long wcount;
	int i;

	if (bench_write_blocked("eMMC RPMB write"))
		return 0;

''')

# 4. NOR flash: erase, program, and setting write protection.
f = UB / "drivers/mtd/spi/spi_flash.c"
edit(f, '#include "sf_internal.h"\n', '#include "sf_internal.h"\n#include <bench_guard.h>\n')
s = f.read_text()
for fn, what in (("int spi_flash_cmd_erase_ops(struct spi_flash *flash, u32 offset, size_t len)\n{\n",
                  "NOR flash erase"),
                 ("static int macronix_lock(struct spi_flash *flash, u32 ofs, size_t len)\n{\n",
                  "NOR flash write protection")):
    guard = f'\tif (bench_write_blocked("{what}"))\n\t\treturn -EPERM;\n'
    if s.count(fn) != 1:
        sys.exit(f"STOP: {fn[:50]!r} not found exactly once")
    if fn + guard not in s:
        # Declarations follow the brace; a statement first is fine in gnu99/gnu11.
        s = s.replace(fn, fn + guard)
        print("guarded:", what)
i = s.index("int spi_flash_cmd_write_ops(struct spi_flash *flash, u32 offset,")
j = s.index("{\n", i) + 2
guard = '\tif (bench_write_blocked("NOR flash program"))\n\t\treturn -EPERM;\n'
if not s[j:].startswith(guard):
    s = s[:j] + guard + s[j:]
    print("guarded: NOR flash program")
f.write_text(s)

# 5. The switch itself, and its command, in the board file (U-Boot proper only).
f = UB / "board/mediatek/mt76x8/pie.c"
s = f.read_text()
marker = "/* --- bench build: read-only storage switch --- */"
if marker not in s:
    s += '''
''' + marker + '''
#ifndef CONFIG_SPL_BUILD
#include <command.h>
#include <bench_guard.h>

int bench_storage_write_ok;

int bench_write_blocked(const char *what)
{
	if (bench_storage_write_ok)
		return 0;
	printf("BLOCKED %s: storage is read-only in this build "
	       "(\\"storagewrite on\\" allows it)\\n", what);
	return 1;
}

static int do_storagewrite(cmd_tbl_t *cmdtp, int flag, int argc,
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

U_BOOT_CMD(
	storagewrite, 2, 0, do_storagewrite,
	"allow or block eMMC and NOR flash writes (blocked at every start)",
	"on|off"
);
#endif
'''
    f.write_text(s)
    print("added: storagewrite switch in pie.c")

# 6. Do not let the debug variant rewrite the identity store's field table.
for mk in ("project/pie.mk", "project/shannon.mk"):
    edit(UFBL / mk, "DEFINES += IDME_UPDATE_TABLE=1\n",
         "# bench build: never rewrite the identity table at start-up\n"
         "# DEFINES += IDME_UPDATE_TABLE=1\n")

# 7. Bench configuration: the debug one, trimmed to fit the NOR, plus tftpput.
src = (UB / "configs/pie_userdebug_defconfig").read_text()
off = ["CMD_ELF", "CMD_LOADB", "CMD_LOADS", "CMD_IMLS", "CMD_FLASH", "CMD_SETEXPR", "REGEX",
       "CMD_ITEST", "CMD_XIMG", "CMD_SOURCE", "CMD_IMPORTENV", "CMD_EXPORTENV", "CMD_EDITENV",
       "CMD_DM", "CMD_CONSOLE", "CMD_MISC"]
out = []
for line in src.splitlines():
    name = line.split("=")[0].replace("CONFIG_", "") if line.startswith("CONFIG_") else None
    if name in off:
        out.append(f"# CONFIG_{name} is not set")
    elif line == "# CONFIG_CMD_TFTPPUT is not set":
        out.append("CONFIG_CMD_TFTPPUT=y")
    elif line == "# CONFIG_SYS_NO_FLASH is not set":
        out.append("CONFIG_SYS_NO_FLASH=y")
    else:
        out.append(line)
(UB / "configs/pie_bench_defconfig").write_text("\n".join(out) + "\n")
print("wrote: configs/pie_bench_defconfig")
