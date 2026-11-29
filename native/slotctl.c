/*
 * slotctl: Linux's side of the two-slot scheme (see the ninth bootloader
 * build, tools/uboot-build/apply_bench9.py).
 *
 *   slotctl show
 *   slotctl confirm
 *   slotctl try <a|b> <tries 1-7>
 *   slotctl park <a|b>
 *   slotctl watch <stream state file> <reached file> <seconds>
 *
 * The camera has two places for a Linux image, slot a and slot b, and a
 * small record that says which to prefer. The record is Amazon's: eight
 * bytes at offset 864 of the "misc" partition (magic, version, and per slot
 * one byte: priority in the low four bits, tries in the next three,
 * "successful" in the top one). The bootloader prefers the slot with the
 * higher priority. A slot that is not marked successful is ON TRIAL: the
 * bootloader takes one off its tries at every start, and when they are used
 * up and Linux has still not marked it successful, it starts the other slot
 * and parks the failed one (priority 1).
 *
 *   show      prints the record and which slot this Linux was started from
 *   confirm   marks the slot this Linux was started from successful and
 *             preferred (priority 15; the other at most 14)
 *   try       after a new image was written to the OTHER slot: that slot
 *             becomes preferred and on trial with that many starts; the
 *             running slot stays usable behind it (priority 14). Refused
 *             unless the running slot is itself marked successful, so that
 *             there is always something proven to fall back to.
 *   park      before a new image is written to the OTHER slot: that slot is
 *             marked as holding nothing startable (priority 1, not
 *             successful, no tries), so that a write that is cut short
 *             leaves a record that tells the truth. Refused for the running
 *             slot, and unless the running slot is marked successful.
 *   watch     run at every start. If the running slot is already marked
 *             successful: nothing to do. If it is on trial: wait until the
 *             camera WORKS, which means all of: the stream program reports
 *             picture (its state file is fresh and says video=1), the
 *             camera has a network address, and somebody has logged in to
 *             the control service since this start (the reached file
 *             exists: proof that the camera can be reached and managed).
 *             When that has held for twenty seconds: confirm. If it has not
 *             come about within <seconds>: restart the camera, which costs
 *             the slot one of its tries and in the end brings the old image
 *             back.
 *
 * It never writes a priority of 0, and it writes one 512-byte block only
 * (the second of "misc"), read first and read back.
 *
 * Times are counted on the clock that only runs forward: the camera's
 * date jumps by years during its start, when the system sets it.
 *
 * $SLOTCTL_DEVICE and $SLOTCTL_SLOT name another device and the running slot
 * (for tests); $SLOTCTL_RESTART another restart command. Root. Static, glibc.
 */
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define DEVICE "/dev/block/platform/mtk-sd.0/by-name/misc"
#define RECORD_OFFSET 864
#define BLOCK 512
#define MAGIC 0x42424100u
#define PRIORITY_PREFERRED 15
#define PRIORITY_BEHIND 14
#define PRIORITY_PARKED 1	/* a slot with nothing known to be startable in it. Never 0: with a
				 * slot at 0, Amazon's first-stage loader stops falling over to
				 * the second copy of the bootloader (apply_bench9.py) */
#define STALE_S 6
#define HOLD_S 20

struct slot {
	int priority, tries, successful;
};

static const char *device;
static unsigned char block[BLOCK];
static struct slot slots[2];
static int valid;

static int read_record(void)
{
	const unsigned char *r = block + RECORD_OFFSET % BLOCK;
	int fd = open(device, O_RDONLY), i;

	if (fd < 0 || pread(fd, block, BLOCK, RECORD_OFFSET / BLOCK * BLOCK) != BLOCK) {
		perror("slotctl: reading the slot record");
		if (fd >= 0)
			close(fd);
		return -1;
	}
	close(fd);
	valid = (r[0] | r[1] << 8 | r[2] << 16 | (unsigned)r[3] << 24) == MAGIC;
	for (i = 0; i < 2; i++) {
		slots[i].priority = valid ? r[5 + i] & 15 : 0;
		slots[i].tries = valid ? r[5 + i] >> 4 & 7 : 0;
		slots[i].successful = valid ? r[5 + i] >> 7 : 0;
	}
	return 0;
}

static int write_record(void)
{
	unsigned char *r = block + RECORD_OFFSET % BLOCK, back[BLOCK];
	int fd, i;

	if (!slots[0].priority && !slots[1].priority) {
		fprintf(stderr, "slotctl: REFUSED: that record would leave no usable slot\n");
		return -1;
	}
	r[0] = MAGIC & 255;
	r[1] = MAGIC >> 8 & 255;
	r[2] = MAGIC >> 16 & 255;
	r[3] = MAGIC >> 24;
	r[4] = 1;
	for (i = 0; i < 2; i++)
		r[5 + i] = (slots[i].priority & 15) | (slots[i].tries & 7) << 4 | (slots[i].successful & 1) << 7;
	if (!valid)
		r[7] = 0;
	fd = open(device, O_RDWR | O_SYNC);
	if (fd < 0 || pwrite(fd, block, BLOCK, RECORD_OFFSET / BLOCK * BLOCK) != BLOCK || fsync(fd) < 0 ||
	    pread(fd, back, BLOCK, RECORD_OFFSET / BLOCK * BLOCK) != BLOCK || memcmp(block, back, BLOCK)) {
		perror("slotctl: writing the slot record");
		if (fd >= 0)
			close(fd);
		return -1;
	}
	close(fd);
	valid = 1;
	return 0;
}

/* The slot this Linux was started from: 0 or 1, or -1 when unknown. */
static int running_slot(void)
{
	const char *forced = getenv("SLOTCTL_SLOT");
	char line[2048], *p;
	FILE *f;

	if (forced && (forced[0] == 'a' || forced[0] == 'b') && !forced[1])
		return forced[0] - 'a';
	f = fopen("/proc/cmdline", "r");
	if (!f)
		return -1;
	if (!fgets(line, sizeof(line), f))
		line[0] = 0;
	fclose(f);
	p = strstr(line, "androidboot.slot_suffix=_");
	if (!p)
		return -1;
	p += strlen("androidboot.slot_suffix=_");
	return *p == 'a' ? 0 : *p == 'b' ? 1 : -1;
}

static void show(int running)
{
	int i;

	printf("running=%c\n", running < 0 ? '?' : 'a' + running);
	printf("record=%s\n", valid ? "valid" : "none");
	for (i = 0; i < 2; i++)
		printf("%c: priority=%d tries=%d successful=%d\n", 'a' + i, slots[i].priority, slots[i].tries,
		       slots[i].successful);
}

static int confirm(int running)
{
	struct slot *x = &slots[running], *y = &slots[!running];

	if (valid && x->successful && x->priority == PRIORITY_PREFERRED && y->priority < PRIORITY_PREFERRED)
		return 0;		/* already so: nothing is written */
	x->successful = 1;
	x->tries = 0;
	x->priority = PRIORITY_PREFERRED;
	if (y->priority > PRIORITY_BEHIND)
		y->priority = PRIORITY_BEHIND;
	if (y->priority < PRIORITY_PARKED) {
		y->priority = PRIORITY_PARKED;
		y->tries = 0;
		y->successful = 0;
	}
	if (write_record())
		return -1;
	fprintf(stderr, "slotctl: slot %c is marked successful and preferred\n", 'a' + running);
	return 0;
}

/* Seconds on the clock that only runs forward. */
static long uptime_s(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec;
}

static long age_of(const char *path)
{
	struct stat st;
	time_t now = time(NULL);

	if (stat(path, &st) < 0)
		return -1;
	return now >= st.st_mtime ? (long)(now - st.st_mtime) : 0;
}

static int video_arriving(const char *state_file)
{
	char line[64];
	long age = age_of(state_file);
	int video = 0;
	FILE *f;

	if (age < 0 || age > STALE_S)
		return 0;
	f = fopen(state_file, "r");
	if (!f)
		return 0;
	while (fgets(line, sizeof(line), f))
		if (!strncmp(line, "video=", 6))
			video = atoi(line + 6);
	fclose(f);
	return video;
}

static int on_a_network(void)
{
	struct ifaddrs *list, *i;
	int yes = 0;

	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;

		if (!a || a->sin_family != AF_INET || !(i->ifa_flags & IFF_UP) || (i->ifa_flags & IFF_LOOPBACK))
			continue;
		if ((ntohl(a->sin_addr.s_addr) >> 16) != 0xa9fe)
			yes = 1;
	}
	freeifaddrs(list);
	return yes;
}

static int watch(int running, const char *state_file, const char *reached_file, int seconds)
{
	long start = uptime_s(), good_since = -1;

	if (valid && slots[running].successful) {
		fprintf(stderr, "slotctl: slot %c is marked successful; nothing to watch\n", 'a' + running);
		return 0;
	}
	fprintf(stderr, "slotctl: slot %c is on trial (%d more start(s)); it has %d s to show that the camera works\n",
		'a' + running, slots[running].tries, seconds);
	for (;;) {
		long now = uptime_s();
		int video = video_arriving(state_file), net = on_a_network(), reached = access(reached_file, F_OK) == 0;

		if (video && net && reached) {
			if (good_since < 0)
				good_since = now;
			if (now - good_since >= HOLD_S) {
				if (read_record() || confirm(running))
					return 1;
				return 0;
			}
		} else {
			good_since = -1;
		}
		/* out of time, unless it is working right now and only the twenty
		 * seconds are still running */
		if (now - start >= seconds && good_since < 0) {
			const char *cmd = getenv("SLOTCTL_RESTART");

			fprintf(stderr, "slotctl: the camera did not come to work in %d s (picture %s, network address %s, "
				"reached by a login %s): restarting\n", seconds, video ? "yes" : "NO", net ? "yes" : "NO",
				reached ? "yes" : "NO");
			sync();
			execl("/system/bin/sh", "sh", "-c", cmd ? cmd : "/system/bin/reboot", (char *)NULL);
			execl("/bin/sh", "sh", "-c", cmd ? cmd : "reboot", (char *)NULL);
			return 1;
		}
		sleep(1);
	}
}

int main(int argc, char **argv)
{
	int running = running_slot();

	device = getenv("SLOTCTL_DEVICE");
	if (!device || !*device)
		device = DEVICE;
	if (argc < 2)
		goto usage;
	if (read_record())
		return 1;
	if (!strcmp(argv[1], "show") && argc == 2) {
		show(running);
		return 0;
	}
	if (running < 0) {
		fprintf(stderr, "slotctl: cannot tell which slot this Linux was started from\n");
		return 1;
	}
	if (!strcmp(argv[1], "confirm") && argc == 2)
		return confirm(running) ? 1 : 0;
	if (!strcmp(argv[1], "try") && argc == 4 && (argv[2][0] == 'a' || argv[2][0] == 'b') && !argv[2][1]) {
		int target = argv[2][0] - 'a', tries = atoi(argv[3]);

		if (target == running) {
			fprintf(stderr, "slotctl: REFUSED: slot %c is the one that is running\n", 'a' + target);
			return 1;
		}
		if (tries < 1 || tries > 7) {
			fprintf(stderr, "slotctl: tries must be 1 to 7\n");
			return 1;
		}
		if (!valid || !slots[running].successful || !slots[running].priority) {
			fprintf(stderr, "slotctl: REFUSED: the running slot %c is not marked successful; "
					"\"slotctl confirm\" first\n", 'a' + running);
			return 1;
		}
		slots[target].priority = PRIORITY_PREFERRED;
		slots[target].tries = tries;
		slots[target].successful = 0;
		slots[running].priority = PRIORITY_BEHIND;
		if (write_record())
			return 1;
		fprintf(stderr, "slotctl: slot %c is preferred and on trial for %d start(s); slot %c stays behind it\n",
			'a' + target, tries, 'a' + running);
		return 0;
	}
	if (!strcmp(argv[1], "park") && argc == 3 && (argv[2][0] == 'a' || argv[2][0] == 'b') && !argv[2][1]) {
		int target = argv[2][0] - 'a';

		if (target == running) {
			fprintf(stderr, "slotctl: REFUSED: slot %c is the one that is running\n", 'a' + target);
			return 1;
		}
		if (!valid || !slots[running].successful || slots[running].priority <= PRIORITY_PARKED) {
			fprintf(stderr, "slotctl: REFUSED: the running slot %c is not marked successful; "
					"\"slotctl confirm\" first\n", 'a' + running);
			return 1;
		}
		if (slots[target].priority == PRIORITY_PARKED && !slots[target].tries && !slots[target].successful)
			return 0;		/* already so: nothing is written */
		slots[target].priority = PRIORITY_PARKED;
		slots[target].tries = 0;
		slots[target].successful = 0;
		if (write_record())
			return 1;
		fprintf(stderr, "slotctl: slot %c is marked as holding nothing startable\n", 'a' + target);
		return 0;
	}
	if (!strcmp(argv[1], "watch") && argc == 5 && atoi(argv[4]) > 0)
		return watch(running, argv[2], argv[3], atoi(argv[4]));
usage:
	fprintf(stderr, "usage: slotctl show | confirm | try <a|b> <tries> | park <a|b> | "
			"watch <state file> <reached file> <seconds>\n");
	return 1;
}
