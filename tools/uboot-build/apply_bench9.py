#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# (derived from U-Boot, which is GPL-2.0-or-later; the MIT licence of the rest of the project does not apply here)
"""Ninth bench change set, on top of apply_bench8.py: the camera can fall back
to its other Linux image by itself, so that a new image can be tried without
a cable.

    python3 apply_bench9.py <dir holding bootable/>

Background. Amazon's two-slot scheme keeps a record in the "misc" partition
(offset 864: magic, and per slot a priority, a tries count and a "successful"
bit). The first-stage loader, which stays Amazon's, reads it only to pick
which copy of this bootloader to load (the slot with the higher priority),
and counts failed starts OF THE BOOTLOADER in a register. Nothing in Amazon's
bootloader falls back when LINUX fails, and the eighth build went to recovery
(fastboot over the cable) on every doubt.

What the ninth build does:

1. Prompt "boot9 # ".
2. It chooses the Linux image itself, from the slot record, whichever copy
   of the bootloader it was loaded from (both copies are the same build):
     - the slot with the higher priority is preferred;
     - if that slot is marked "successful", it is started;
     - if not, it is on trial: its tries count is taken down by one BEFORE
       its image is read, and it is started. If that count cannot be
       written, the trial does not go ahead. When the count is used up and
       Linux has still not marked the slot successful, the other slot is
       started and the failed one is PARKED: priority 1, no tries, not
       successful. (Not priority 0: with a slot at 0 Amazon's first-stage
       loader no longer falls over to the second copy of the bootloader
       when the first one fails, it goes to the NOR copy.);
     - a preferred slot on trial whose image is not one of ours, or
       damaged, is parked the same way. A slot marked successful whose
       image cannot be read or checked (read twice) is NOT parked: the
       other slot is started this once and the record stays as it is;
     - a slot is only ever given up in favour of the other when the other's
       image has just been read and checked. Otherwise the camera keeps
       trying what it has. This code never writes a priority of 0;
     - an image that passes all this and is then refused by bootm, or does
       not start: the other slot's image is tried in the same run;
     - last resort, record unreadable or without a valid magic: slot a,
       then slot b, whichever holds an intact image of ours; the record is
       left alone.
   When nothing could be started although the bootloader came from the
   eMMC, it waits a minute and restarts (a key on the console in that
   minute gives recovery): the cause may pass, and waiting in recovery is
   no use to a camera without a cable. Recovery (fastboot) is left for:
   started from the NOR backup (reset button held at power-up, or both
   bootloader copies bad).
3. The slot record is the one thing this build writes by itself: one
   512-byte block of "misc" (the second, which holds offset 864), read
   first, changed in eight bytes, written, read back. Amazon's own record
   functions (which write the first block too, from an uninitialised
   buffer) stay blocked by the storage switch as before.
4. The kernel command line names the slot actually started
   (androidboot.slot_suffix); Amazon's code wrote it earlier, from the
   record's priorities.
5. The eighth build's "previous start did not finish: recovery" is gone: a
   start that dies before Linux now costs the trial slot one of its tries,
   and the first-stage loader's own count still guards the bootloader
   copies. A failed Ethernet start-up no longer blocks Linux (recovery
   would be no use without it either).
6. New command "slots": shows the record; "slots set <a|b> <priority>
   <tries> <successful>" changes one slot (needs "storagewrite on";
   numbers out of range, a priority of 0 and equal priorities are refused).
7. The kernel is told "panic=5": it restarts five seconds after a panic.
   Amazon's setting is to stop for ever, and before Linux's own watchdog
   program runs nothing else would restart a camera whose new image has no
   working init. The restart costs the trial slot a try, as it should.
8. handle_boot_fail() no longer calls Amazon's "mark this slot unbootable"
   at all (in the eighth build only the storage switch stopped it): a
   failing COPY OF THE BOOTLOADER says nothing about the Linux images.

NOT closed by this build, known: between the jump to Linux and the start of
Linux's watchdog program the hardware watchdog is off, as in Amazon's build
(their comment: left on, it fires when the kernel sets up its own). A new
image whose kernel panics restarts (7). A new image in which init runs but
neither our programs nor a restart come about just sits there, unconfirmed.
The way out needs no cable: every power cycle costs the trial a try, and
after the last one the old image is back.

Linux's part (not in this file): mark the running slot successful once the
camera works (tools: native/slotctl.c), restart if it does not come to work,
and never write a record in which no slot is usable.
"""
import sys

root = sys.argv[1] + "/bootable/bootloader/u-boot/mt7628/"
PIE = "board/mediatek/mt76x8/pie.c"


def patch(path, old, new, count=1):
    s = open(root + path).read()
    if s.count(old) != count:
        sys.exit(f"STOP: expected {count} match(es) in {path} for {old[:50]!r}, found {s.count(old)}")
    open(root + path, "w").write(s.replace(old, new))
    print("patched:", path)


def replace_between(path, start, end, new):
    """Replace from the one occurrence of start up to and including the next occurrence of end."""
    s = open(root + path).read()
    if s.count(start) != 1:
        sys.exit(f"STOP: expected one match in {path} for {start[:50]!r}, found {s.count(start)}")
    a = s.index(start)
    b = s.find(end, a)
    if b < 0:
        sys.exit(f"STOP: no end marker in {path} after {start[:50]!r}")
    open(root + path, "w").write(s[:a] + new + s[b + len(end):])
    print("replaced a block in:", path)


# 1. prompt
patch("include/configs/shannon.h", '"bench8 # "', '"boot9 # "')

# 4. the slot named on the kernel command line: the one actually started
patch(PIE, "char *private_bootargs = NULL;\n",
      "char *private_bootargs = NULL;\n"
      "\n"
      "/* BENCH (ninth build): the slot whose Linux image is being started, once\n"
      " * do_pie_autoboot() has chosen; -1 before that. */\n"
      "static int bench_linux_slot = -1;\n")

NEW = r'''/*
 * BENCH, ninth build: which Linux image to start, and falling back by
 * itself. See tools/uboot-build/apply_bench9.py in the project for the rules.
 */
#include <memalign.h>
#include <part.h>

extern int bench_storage_write_ok;

#define BENCH_SLOT_BLOCK	(OFFSETOF_SLOT_SUFFIX / 512)	/* block of "misc" holding the record */
#define BENCH_SLOT_IN_BLOCK	(OFFSETOF_SLOT_SUFFIX % 512)
#define BENCH_PRIORITY_PARKED	1	/* a slot given up: never 0, see apply_bench9.py */
#define BENCH_RETRY_SECONDS	60

/* The eMMC and the block of "misc" that holds the slot record; 0 when found. */
static int bench_slot_block(struct blk_desc **descp, lbaint_t *blockp)
{
	struct blk_desc *desc = NULL;
	disk_partition_t info;

	if (blk_driver_lookup_type(IF_TYPE_MMC)->get_dev(0, &desc) || !desc)
		return -1;
	if (blk_select_hwpart_devnum(IF_TYPE_MMC, 0, 0))
		return -1;
	if (part_get_info_efi_by_name(desc, "misc", &info) != 0 ||
	    info.blksz != 512 || info.size <= BENCH_SLOT_BLOCK)
		return -1;
	*descp = desc;
	*blockp = info.start + BENCH_SLOT_BLOCK;
	return 0;
}

static int bench_slots_read(boot_ctrl_t *b)
{
	ALLOC_CACHE_ALIGN_BUFFER(unsigned char, blk, 512);
	struct blk_desc *desc;
	lbaint_t block;

	if (bench_slot_block(&desc, &block) || blk_dread(desc, block, 1, blk) != 1)
		return -1;
	memcpy(b, blk + BENCH_SLOT_IN_BLOCK, sizeof(*b));
	return 0;
}

/*
 * The one write this build makes by itself: the block of "misc" holding the
 * slot record, read, changed in the record's eight bytes, written, read
 * back. Nothing is written when the record already says the same.
 */
static int bench_slots_write(const boot_ctrl_t *b)
{
	ALLOC_CACHE_ALIGN_BUFFER(unsigned char, blk, 512);
	ALLOC_CACHE_ALIGN_BUFFER(unsigned char, back, 512);
	struct blk_desc *desc;
	lbaint_t block;
	int was = bench_storage_write_ok;
	ulong n;

	if (bench_slot_block(&desc, &block) || blk_dread(desc, block, 1, blk) != 1) {
		printf("BENCH: the slot record cannot be read; not written\n");
		return -1;
	}
	if (!memcmp(blk + BENCH_SLOT_IN_BLOCK, b, sizeof(*b)))
		return 0;
	memcpy(blk + BENCH_SLOT_IN_BLOCK, b, sizeof(*b));
	bench_storage_write_ok = 1;	/* for this one block */
	n = blk_dwrite(desc, block, 1, blk);
	bench_storage_write_ok = was;
	if (n != 1 || blk_dread(desc, block, 1, back) != 1 || memcmp(blk, back, 512)) {
		printf("BENCH: the slot record could not be written\n");
		return -1;
	}
	return 0;
}

static void bench_slots_print(const boot_ctrl_t *b)
{
	int i;

	if (b->magic != BOOTCTRL_MAGIC) {
		printf("slot record: no valid record (magic 0x%08x)\n", b->magic);
		return;
	}
	for (i = 0; i < 2; i++)
		printf("slot %c: priority %d, tries %d, successful %d\n", 'a' + i,
		       b->slot_info[i].priority, b->slot_info[i].tries_remaining,
		       b->slot_info[i].successful_boot);
}

/*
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
 * The boot image of a slot into RAM at the load address, and checked: marked
 * "bench", a header exactly as tools/make_bootimg.py writes it, and kernel
 * and ramdisk matching the SHA-1 in the header. 0 when it is all that; says
 * why when not. The watchdog is kicked first: one image is read and
 * checked well inside its time, and this may run three times in one start.
 */
static int bench_load_slot_once(int slot)
{
	static const uint32_t mmc_blk_size = 512;
	const struct andr_img_hdr *hdr =
		(const struct andr_img_hdr *)CONFIG_SYS_LOAD_ADDR;
	lbaint_t mmc_block, image_blocks;
	int image_size;

	kick_watchdog();
	mmc_block = get_pie_boot_partition_base(slot);
	if (!mmc_block) {
		printf("BENCH: slot %c: no boot partition found\n", 'a' + slot);
		return -1;
	}
	/* The header first, and nothing more unless it is one of ours */
	if (read_mmc(CONFIG_SYS_LOAD_ADDR, mmc_block, 1)) {
		printf("BENCH: slot %c: the boot partition cannot be read\n", 'a' + slot);
		return -1;
	}
	if (memcmp(hdr->magic, ANDR_BOOT_MAGIC, ANDR_BOOT_MAGIC_SIZE) != 0 ||
	    strncmp((const char *)hdr->name, "bench", 5) != 0) {
		printf("BENCH: slot %c: the boot image is not marked \"bench\": not read, not started\n",
		       'a' + slot);
		return -1;
	}
	/* Size from the header: image plus the signature area behind it */
	image_size = pre_bootm_get_image_info(NULL, 0, 0, NULL);
	if (hdr->page_size != 4096 || hdr->second_size != 0 ||
	    hdr->kernel_addr != 0x80b00000 ||
	    hdr->kernel_size == 0 || hdr->ramdisk_size == 0 ||
	    hdr->kernel_size > (8 << 20) || hdr->ramdisk_size > (8 << 20) ||
	    image_size != (int)(4096 + ALIGN(hdr->kernel_size, 4096) +
				ALIGN(hdr->ramdisk_size, 4096) +
				CONFIG_SECURE_BOOT_SIGNATURE_SIZE) ||
	    image_size < (1 << 20) || image_size > (12 << 20)) {
		printf("BENCH: slot %c: boot image size %d, page %u, kernel %u at 0x%x, ramdisk %u, second %u: "
		       "not a header as our tool writes it\n",
		       'a' + slot, image_size, hdr->page_size, hdr->kernel_size, hdr->kernel_addr,
		       hdr->ramdisk_size, hdr->second_size);
		return -1;
	}
	image_blocks = ((lbaint_t)image_size + (mmc_blk_size - 1)) / mmc_blk_size;
	if (read_mmc(CONFIG_SYS_LOAD_ADDR + mmc_blk_size, mmc_block + 1, image_blocks - 1)) {
		printf("BENCH: slot %c: the boot image cannot be read\n", 'a' + slot);
		return -1;
	}
	if (!bench_image_id_ok(hdr)) {
		printf("BENCH: slot %c: the boot image does not match the checksum in its header (damaged?)\n",
		       'a' + slot);
		return -1;
	}
	/*
	 * What bootm will refuse, found here already, where the other slot can
	 * still be chosen: the header's command line is not covered by the
	 * checksum above.
	 */
	{
		static char cl[ANDR_BOOT_ARGS_SIZE + 1];
		char *c;

		if (!memchr(hdr->cmdline, 0, ANDR_BOOT_ARGS_SIZE)) {
			printf("BENCH: slot %c: the boot image's command line is not terminated\n", 'a' + slot);
			return -1;
		}
		memcpy(cl, hdr->cmdline, ANDR_BOOT_ARGS_SIZE);
		cl[ANDR_BOOT_ARGS_SIZE] = '\0';
		/* the kernel reads '-' and '_' in parameter names as the same */
		for (c = cl; *c; c++)
			if (*c == '-')
				*c = '_';
		if (strstr(cl, "pie_nor_spi") || strstr(cl, "mtdparts")) {
			printf("BENCH: slot %c: the boot image's command line sets NOR partitions\n", 'a' + slot);
			return -1;
		}
	}
	return 0;
}

/* The same, read a second time when the first attempt fails: one bad read
 * must not decide anything. */
static int bench_load_slot(int slot)
{
	if (!bench_load_slot_once(slot))
		return 0;
	printf("BENCH: slot %c: once more\n", 'a' + slot);
	return bench_load_slot_once(slot);
}

/*
 * Which slot's Linux image to start; its image is in RAM, checked, when
 * this returns 0 or 1. -1: neither slot holds an intact image of ours.
 */
static int bench_choose_slot(void)
{
	boot_ctrl_t b;
	int first, other, slot;

	if (bench_slots_read(&b)) {
		printf("BENCH: the slot record cannot be read\n");
	} else if (b.magic != BOOTCTRL_MAGIC) {
		printf("BENCH: no valid slot record (magic 0x%08x); it is left as it is\n", b.magic);
	} else {
		slot_metadata_t *x, *y;
		int spent = 0;

		first = b.slot_info[1].priority > b.slot_info[0].priority ? 1 : 0;
		other = !first;
		x = &b.slot_info[first];
		y = &b.slot_info[other];
		if (x->priority > 0) {
			int proven = x->successful_boot;

			if (!proven) {
				if (x->tries_remaining > 0) {
					/* counted before the image is read, so that a start
					 * that dies on the way counts too */
					x->tries_remaining--;
					printf("BENCH: slot %c is on trial: %d more start(s) after this one\n",
					       'a' + first, x->tries_remaining);
					if (bench_slots_write(&b)) {
						/* a trial that cannot be counted would never end */
						printf("BENCH: the trial cannot be counted: it does not go ahead\n");
						x->tries_remaining++;
						spent = 1;
					}
				} else {
					spent = 1;
				}
			}
			if (!spent && !bench_load_slot(first))
				return first;
			printf("BENCH: slot %c %s\n", 'a' + first,
			       spent ? "is on trial and has no start left (or none that could be counted)" :
				       "cannot be started");
			if (y->priority > 0 && !bench_load_slot(other)) {
				if (proven) {
					/* a slot that has worked is not given up for one bad day */
					printf("BENCH: starting slot %c this once; the record stays as it is\n",
					       'a' + other);
					return other;
				}
				x->priority = BENCH_PRIORITY_PARKED;
				x->tries_remaining = 0;
				x->successful_boot = 0;
				if (y->priority <= BENCH_PRIORITY_PARKED)
					y->priority = BENCH_PRIORITY_PARKED + 1;
				bench_slots_write(&b);
				printf("BENCH: falling back to slot %c; slot %c is parked until it is written again\n",
				       'a' + other, 'a' + first);
				return other;
			}
			printf("BENCH: slot %c is no alternative\n", 'a' + other);
			if (spent && !bench_load_slot(first)) {
				printf("BENCH: nothing else to start: slot %c again\n", 'a' + first);
				return first;
			}
		} else {
			printf("BENCH: the slot record names no usable slot\n");
		}
	}
	/* last resort: whatever holds an intact image of ours; the record stays as it is */
	for (slot = 0; slot < 2; slot++) {
		if (!bench_load_slot(slot)) {
			printf("BENCH: last resort: slot %c holds an intact image of ours\n", 'a' + slot);
			return slot;
		}
	}
	return -1;
}

/* The slot on the kernel command line: the one being started. Amazon's code
 * put the parameter there earlier, from the record's priorities. */
static void bench_set_slot_suffix(int slot)
{
	static const char param[] = "androidboot.slot_suffix=_";
	char *p = private_bootargs ? strstr(private_bootargs, param) : NULL;

	if (p && (p[sizeof(param) - 1] == 'a' || p[sizeof(param) - 1] == 'b')) {
		p[sizeof(param) - 1] = 'a' + slot;
	} else {
		/* not there (it always has been): add it, Linux must know its slot */
		printf("BENCH: no slot parameter on the kernel command line: added\n");
		append_bootargs(slot ? "androidboot.slot_suffix=_b" : "androidboot.slot_suffix=_a");
	}
}

/*
 * Nothing could be started, and this bootloader came from the eMMC, so no
 * button was held: wait a minute and restart. The cause may pass (a read
 * error), and a camera without a cable gains nothing by waiting in
 * recovery. The first-stage loader's count is cleared first: this is not a
 * failure of this copy of the bootloader. A key on the console: recovery.
 */
static void bench_retry_later(const char *why)
{
	int i;

	printf("BENCH: %s\n", why);
	printf("BENCH: restarting in %d s; any key for recovery (fastboot)\n", BENCH_RETRY_SECONDS);
	boot_status_complete(false);
	for (i = 0; i < BENCH_RETRY_SECONDS * 10; i++) {
		kick_watchdog();
		if (tstc()) {
			(void)getc();
			bench_recovery("key pressed: recovery");
			return;
		}
		mdelay(100);
	}
	printf("BENCH: restarting\n");
	_machine_restart();
}

/*
 * BENCH: replaces Amazon's do_pie_autoboot().
 *
 * Started from the NOR backup: recovery, nothing on the eMMC is started.
 * Otherwise: the Linux image the slot record and the images themselves point
 * to (bench_choose_slot()), whichever copy of this bootloader is running.
 * Recovery only when neither slot holds an intact image of ours.
 */
int do_pie_autoboot(void)
{
	static char scratch_ram_str[9] = {0};
	static char *argv[1];
	const struct andr_img_hdr *hdr =
		(const struct andr_img_hdr *)CONFIG_SYS_LOAD_ADDR;
	int slot, failed_starts, attempt;

	if (get_uboot_boot_slot() == INVALID_BOOT_SLOT_VAL) {
		bench_recovery("started from the NOR backup: recovery, nothing on the eMMC is started");
		return 0;
	}
	if (!ethinit)
		printf("BENCH: Ethernet did not initialise; Linux is started all the same\n");
	failed_starts = TS2_UBOOT_GET_VAL(readl((volatile u32 *)TESTSTAT2_REG), COUNT);
	if (failed_starts >= 2)
		printf("BENCH: note: the loader counts %d starts in a row of this copy of the bootloader\n",
		       failed_starts);

	boot_status_waypoint();
	if (blk_select_hwpart_devnum(IF_TYPE_MMC, 0, 0)) {
		bench_retry_later("cannot select the eMMC main area");
		return 0;
	}
	slot = bench_choose_slot();
	if (slot < 0) {
		bench_retry_later("neither slot holds an intact image of ours");
		return 0;
	}
	/* a kernel that panics restarts, where Amazon's setting stops for ever */
	if (!private_bootargs || !strstr(private_bootargs, "panic="))
		append_bootargs("panic=5");
	/* Amazon's thermal check: may delay the start when the board is hot */
	pie_thermal_check();
	snprintf(scratch_ram_str, sizeof(scratch_ram_str), "%08x", CONFIG_SYS_LOAD_ADDR);
	argv[0] = scratch_ram_str;
	for (attempt = 0; attempt < 2; attempt++) {
		bench_linux_slot = slot;
		bench_set_slot_suffix(slot);
		boot_status_waypoint();
		printf("BENCH: starting the boot image \"%.16s\" from slot %d\n",
		       (const char *)hdr->name, slot);
		do_bootm_states(NULL, 0, 1, argv,
				BOOTM_STATE_START | BOOTM_STATE_FINDOS |
				BOOTM_STATE_FINDOTHER | BOOTM_STATE_LOADOS |
				BOOTM_STATE_OS_CMDLINE | BOOTM_STATE_OS_PREP |
				BOOTM_STATE_OS_FAKE_GO | BOOTM_STATE_OS_GO,
				&images, 1);
		/* Only reached when the image was refused or did not start:
		 * the other slot's image, once, if it is one of ours and intact */
		printf("BENCH: slot %c: the boot image was refused or did not start\n", 'a' + slot);
		slot = !slot;
		if (attempt || bench_load_slot(slot))
			break;
	}
	bench_retry_later("no boot image could be started");
	return 0;
}

/* "slots": show the slot record, or change one slot of it. */
static int do_slots(cmd_tbl_t *cmdtp, int flag, int argc, char * const argv[])
{
	boot_ctrl_t b;
	int slot;

	if (blk_select_hwpart_devnum(IF_TYPE_MMC, 0, 0) || bench_slots_read(&b)) {
		printf("the slot record cannot be read\n");
		return 1;
	}
	if (argc == 1) {
		bench_slots_print(&b);
		return 0;
	}
	if (argc != 6 || strcmp(argv[1], "set") || (strcmp(argv[2], "a") && strcmp(argv[2], "b")))
		return CMD_RET_USAGE;
	if (!bench_storage_write_ok) {
		printf("BLOCKED: \"storagewrite on\" first\n");
		return 1;
	}
	slot = argv[2][0] - 'a';
	{
		ulong v[3], max[3] = { 15, 7, 1 };
		char *end;
		int i;

		for (i = 0; i < 3; i++) {
			v[i] = simple_strtoul(argv[3 + i], &end, 10);
			if (end == argv[3 + i] || *end || v[i] > max[i]) {
				printf("REFUSED: priority 1-15, tries 0-7, successful 0 or 1\n");
				return 1;
			}
		}
		if (b.magic != BOOTCTRL_MAGIC) {
			printf("REFUSED: there is no valid record to change (Linux writes one: slotctl confirm)\n");
			return 1;
		}
		/* never 0, and never equal: Amazon's code rewrites a record whose
		 * priorities are equal, and with a 0 its loader stops falling over
		 * between the bootloader copies */
		if (v[0] == 0 || v[0] == b.slot_info[!slot].priority) {
			printf("REFUSED: the priority must be 1 to 15 and differ from the other slot's\n");
			return 1;
		}
		b.slot_info[slot].priority = v[0];
		b.slot_info[slot].tries_remaining = v[1];
		b.slot_info[slot].successful_boot = v[2];
	}
	if (bench_slots_write(&b))
		return 1;
	bench_slots_print(&b);
	return 0;
}

U_BOOT_CMD(
	slots, 6, 0, do_slots,
	"show the slot record, or change one slot (after \"storagewrite on\")",
	"\nslots set <a|b> <priority 0-15> <tries 0-7> <successful 0|1>"
);
'''

# 8. a failing copy of the bootloader says nothing about the Linux images
patch(PIE,
      """		printf("Failed to boot slot (%d) - marking invalid\\n", selslot);

		pie_set_slot_as_unbootable(selslot);
""",
      """		/* BENCH (ninth build): reported, not acted on. The slot record is
		 * about the Linux images now; see apply_bench9.py. */
		printf("BENCH: the loader reports that the bootloader copy in slot %d did not start\\n", selslot);
""")

# 2, 3, 5, 6, 7: from the checksum helper up to the end of do_pie_autoboot()
replace_between(
    PIE,
    """/*
 * BENCH: the header's id field holds, as mkbootimg writes it, the SHA-1 of
""",
    """	/* Only reached when the image was refused or did not start */
	bench_recovery("the boot image was refused or did not start");
	return 0;
}
""",
    NEW)
print("done: ninth bench change set applied")
