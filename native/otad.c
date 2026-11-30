/*
 * otad: installs a new Linux image that arrived over the network.
 *
 *   otad <incoming file> <owner uid> <status dir> <slotctl program>
 *        <device pattern> <restart command> <record file> <version file>
 *        [test-files]
 *
 * The control service (native/speakd.c, not root) takes an update file from
 * somebody who has the camera's login and puts it down as <incoming file>.
 * This program, root, is the only thing that writes an image to the camera's
 * storage, and the login alone does not get one past it: the update must be
 * SIGNED with the owner's update key, whose public half is compiled in here
 * (native/update-key.h; the private half never leaves the owner's PC, see
 * tools/update_sign.py for the file format).
 *
 * The directory of <incoming file> is made here at every start, in RAM
 * (/tmp), and handed to <owner uid>: nothing sent to the camera is written
 * to its storage before it has been checked, and whatever a misbehaving
 * control service leaves there is gone with the next restart.
 *
 * What it does with an incoming file, in this order, stopping at the first
 * thing that is not right:
 *
 *   1. takes it only if it is a plain file owned by <owner uid> of a sane
 *      size, reads ALL of it into its own memory and deletes the file: from
 *      here on nothing another program does can change what is checked
 *   2. checks the Ed25519 signature over the manifest, then that the image
 *      is as long as the manifest says and has its SHA-512
 *   3. checks that it is a boot image as tools/make_bootimg.py writes them
 *      and the bootloader (ninth build) starts them: Android boot header,
 *      the name of the manifest, starting with "bench", 4 kB pages, the
 *      kernel's address, no second stage, 1 to 12 MB and exactly as long as
 *      its header says, and a kernel command line that does not mention the
 *      NOR chip's partitions (the hard rule of this project). The bootloader
 *      checks all of this again at every start, and the image's own SHA-1.
 *   3a. NO GOING BACK without somebody at the camera. An image's name is
 *      "bench" and a number ("bench26"; letters may follow), and the name is
 *      inside what is signed. An update whose number is lower than that of
 *      the image that is running (<version file>) is refused, so that an
 *      old image with a known fault cannot be put back by somebody who has
 *      the login and an old update file. Unless the button on the camera was
 *      pressed in the last five minutes: keyd (native/keyd.c) keeps the file
 *      /tmp/keyd/pressed for that long ($OTAD_PRESSED names another, for
 *      tests). The same number is always accepted. The return to the image
 *      before, when a trial fails, is not an installation and not touched
 *      by this.
 *   4. asks slotctl which slot is running; refuses unless that slot is
 *      marked successful (an image still on trial is not something to fall
 *      back to)
 *   5. "slotctl park <other slot>": while it is being written, the other
 *      slot is marked as holding nothing startable
 *   6. writes the image to the other slot's partition, has the kernel
 *      forget its copy, reads the partition back and compares every byte
 *   7. "slotctl try <other slot> 3": the new image is preferred and on trial
 *      for three starts; notes what was installed in <record file>
 *   8. restarts the camera, and takes up nothing more
 *
 * After the restart the bootloader starts the new image, and "slotctl
 * watch" marks it successful once the camera works: picture, a network
 * address, a login accepted. If that does not happen, three starts later
 * the bootloader goes back to the image that is running now. This program
 * never touches the slot that is running, the bootloader, the NOR chip or
 * the slot record itself (slotctl does the last, one block).
 *
 * <status dir>/status tells the control service how far it is, as lines
 * "key=value": state (idle, checking, writing, restarting, refused,
 * failed), detail, name (of the update in hand), seq (how many files have
 * been taken up since the start: whoever sent one waits for it to change),
 * and about the last update that was installed: last_name, last_slot,
 * last_result (installed, trial, or not-running: the camera went back to
 * the image before it). Its messages go to <status dir>/log.
 *
 * <device pattern> is the partition's path with %c where the slot's letter
 * goes. With the last argument "test-files" it may name plain files, and
 * the camera is not restarted by other means when the restart command does
 * not do it. Root. Static, glibc.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "third-party/tweetnacl/tweetnacl.h"

#ifndef UPDATE_KEY_FILE
#define UPDATE_KEY_FILE "update-key.h"
#endif
static const unsigned char update_key[] = {
#include UPDATE_KEY_FILE
};
_Static_assert(sizeof(update_key) == crypto_sign_PUBLICKEYBYTES, "the update key must be 32 bytes");

#define MAGIC "CLOUDCAM-UPDATE1"
#define MAGIC_LEN 16
#define MANIFEST 256
#define HEADER (MAGIC_LEN + crypto_sign_BYTES + MANIFEST)
/* what the bootloader's bench_load_slot_once() accepts (tools/uboot-build/apply_bench9.py) */
#define IMAGE_MIN (1L << 20)
#define IMAGE_MAX (12L << 20)
#define PART_MAX (8L << 20)	/* kernel, ramdisk: each at most this */
#define PAGE 4096L
#define KERNEL_ADDR 0x80b00000u
#define SIGNATURE_AREA 8192L	/* behind the ramdisk, unused by us */
#define TRIAL_STARTS 3
#define CHUNK 65536
#define RESTART_WAIT_S 60
/* Android boot image header */
#define BOOT_KERNEL_SIZE 8
#define BOOT_KERNEL_ADDR 12
#define BOOT_RAMDISK_SIZE 16
#define BOOT_SECOND_SIZE 24
#define BOOT_PAGE_SIZE 36
#define BOOT_NAME 48
#define BOOT_NAME_LEN 16
#define BOOT_CMDLINE 64
#define BOOT_CMDLINE_LEN 512
#define BOOT_EXTRA 608
#define BOOT_EXTRA_LEN 1024

static const char *incoming, *status_dir, *slotctl, *device_pattern, *restart_command, *record_file, *version_file;
static uid_t owner;
static int test_files;
static const char *pressed_file = "/tmp/keyd/pressed";	/* keyd's: the button was pressed a moment ago */
static char in_hand[BOOT_NAME_LEN + 1];	/* the name of the update being handled, or "" */
static char last_name[BOOT_NAME_LEN + 1], last_result[16];
static int last_slot = -1;
static unsigned int seq;		/* files taken up since the start */
static char cur_state[16] = "idle", cur_detail[200];

/* TweetNaCl wants this to exist. Nothing here makes a key or a nonce. */
void randombytes(unsigned char *out, unsigned long long n)
{
	(void)out;
	(void)n;
	abort();
}

/* Only what is safe to hand on inside a line of text and a JSON string. */
static void clean(char *s)
{
	for (; *s; s++)
		if (*s < 32 || *s > 126 || *s == '"' || *s == '\\')
			*s = '?';
}

/* Writes the status file from what is known now. */
static void write_status(void)
{
	char path[300], tmp[310];
	int fd;
	FILE *f;

	snprintf(path, sizeof(path), "%s/status", status_dir);
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0644);
	f = fd >= 0 ? fdopen(fd, "w") : NULL;
	if (!f) {
		if (fd >= 0)
			close(fd);
		return;
	}
	fprintf(f, "state=%s\ndetail=%s\nname=%s\nseq=%u\nlast_name=%s\nlast_slot=%s\nlast_result=%s\n", cur_state,
		cur_detail, in_hand, seq, last_name, last_slot == 0 ? "a" : last_slot == 1 ? "b" : "", last_result);
	if (fclose(f) || rename(tmp, path))
		unlink(tmp);
}

static void set_status(const char *state, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

static void set_status(const char *state, const char *fmt, ...)
{
	char detail[sizeof(cur_detail)];
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(detail, sizeof(detail), fmt, ap);
	va_end(ap);
	clean(detail);
	/* the log gets a line when something changes, not one a second */
	if (strcmp(state, cur_state) || strcmp(detail, cur_detail))
		fprintf(stderr, "otad: %s%s%s\n", state, *detail ? ": " : "", detail);
	snprintf(cur_state, sizeof(cur_state), "%s", state);
	strcpy(cur_detail, detail);
	write_status();
}

struct slots {
	int running, valid, priority[2], tries[2], successful[2];
};

/* What "slotctl show" says. 0 when all of it was understood. (No popen:
 * that wants /bin/sh, which this system does not have, and no shell is
 * needed.) */
static int ask_slots(struct slots *s)
{
	char line[100];
	int seen = 0, i, fds[2], status;
	pid_t pid;
	FILE *p;

	memset(s, 0, sizeof(*s));
	s->running = -1;
	if (pipe(fds) < 0)
		return -1;
	pid = fork();
	if (pid < 0) {
		close(fds[0]);
		close(fds[1]);
		return -1;
	}
	if (pid == 0) {
		dup2(fds[1], 1);
		close(fds[0]);
		close(fds[1]);
		execl(slotctl, "slotctl", "show", (char *)NULL);
		_exit(127);
	}
	close(fds[1]);
	p = fdopen(fds[0], "r");
	if (!p) {
		close(fds[0]);
		waitpid(pid, &status, 0);
		return -1;
	}
	while (fgets(line, sizeof(line), p)) {
		if (!strncmp(line, "running=", 8) && (line[8] == 'a' || line[8] == 'b')) {
			s->running = line[8] - 'a';
			seen |= 1;
		} else if (!strncmp(line, "record=", 7)) {
			s->valid = !strncmp(line + 7, "valid", 5);
			seen |= 2;
		} else if ((line[0] == 'a' || line[0] == 'b') && line[1] == ':') {
			i = line[0] - 'a';
			if (sscanf(line + 2, " priority=%d tries=%d successful=%d", &s->priority[i], &s->tries[i],
				   &s->successful[i]) == 3)
				seen |= 4 << i;
		}
	}
	fclose(p);
	if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0 || seen != 15)
		return -1;
	return 0;
}

/* Runs "slotctl <verb> <slot letter> [<number>]"; 0 when it said yes. */
static int tell_slots(const char *verb, int slot, int number)
{
	char letter[2] = { 'a' + slot, 0 }, num[16];
	int status;
	pid_t pid = fork();

	if (pid < 0)
		return -1;
	if (pid == 0) {
		snprintf(num, sizeof(num), "%d", number);
		if (number > 0)
			execl(slotctl, "slotctl", verb, letter, num, (char *)NULL);
		else
			execl(slotctl, "slotctl", verb, letter, (char *)NULL);
		_exit(127);
	}
	if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
		return -1;
	return 0;
}

static void first_line(const char *path, char *out, size_t outsz)
{
	FILE *f = fopen(path, "r");

	out[0] = 0;
	if (!f)
		return;
	if (!fgets(out, outsz, f))
		out[0] = 0;
	fclose(f);
	out[strcspn(out, "\r\n")] = 0;
}

/* The number in an image's name ("bench26x": 26), or -1 when there is none. */
static long build_of(const char *name)
{
	long v = 0;
	int i;

	if (strncmp(name, "bench", 5) || name[5] < '0' || name[5] > '9')
		return -1;
	for (i = 5; name[i] >= '0' && name[i] <= '9' && i < 5 + 6; i++)
		v = v * 10 + (name[i] - '0');
	return v;
}

/* Was the button pressed a moment ago? keyd's mark: a plain file of root's
 * (of ours, in a test). */
static int pressed(void)
{
	struct stat st;

	return lstat(pressed_file, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == geteuid();
}

/* What became of the last update that was installed: read our note of it
 * and compare with what is running. 0 when that could be told. */
static int look_at_last(void)
{
	char line[100], version[40];
	struct slots s;
	FILE *f = fopen(record_file, "r");

	last_name[0] = last_result[0] = 0;
	last_slot = -1;
	if (!f)
		return 0;
	while (fgets(line, sizeof(line), f)) {
		line[strcspn(line, "\r\n")] = 0;
		if (!strncmp(line, "name=", 5))
			snprintf(last_name, sizeof(last_name), "%.*s", BOOT_NAME_LEN, line + 5);
		else if (!strncmp(line, "slot=", 5) && (line[5] == 'a' || line[5] == 'b') && !line[6])
			last_slot = line[5] - 'a';
	}
	fclose(f);
	clean(last_name);
	if (!last_name[0] || last_slot < 0) {
		last_name[0] = 0;
		last_slot = -1;
		return 0;
	}
	first_line(version_file, version, sizeof(version));
	if (ask_slots(&s))
		return -1;
	if (s.running != last_slot || strcmp(version, last_name))
		strcpy(last_result, "not-running");
	else
		strcpy(last_result, s.successful[s.running] ? "installed" : "trial");
	return 0;
}

/* The value of "key=" in the manifest's text, or NULL. The manifest is
 * lines of text ending in a line feed, then zero bytes. The first line with
 * the key counts. */
static const char *manifest_value(const char *text, const char *key, char *out, size_t outsz)
{
	size_t klen = strlen(key), n;
	const char *p = text;

	while (*p) {
		const char *eol = strchr(p, '\n');

		if (!eol)
			return NULL;
		if (!strncmp(p, key, klen) && p[klen] == '=') {
			n = eol - (p + klen + 1);
			if (n >= outsz)
				return NULL;
			memcpy(out, p + klen + 1, n);
			out[n] = 0;
			return out;
		}
		p = eol + 1;
	}
	return NULL;
}

static uint32_t le32(const unsigned char *p)
{
	return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}

/* Does this command line field name the NOR chip's partitions? The kernel
 * reads '-' and '_' in parameter names as the same. A field that is not
 * terminated counts as doing so. */
static int names_nor(const unsigned char *field, size_t len)
{
	static char text[BOOT_EXTRA_LEN + 1];
	size_t i;

	if (len > BOOT_EXTRA_LEN || !memchr(field, 0, len))
		return 1;
	for (i = 0; i < len; i++)
		text[i] = field[i] == '-' ? '_' : (char)field[i];
	text[len] = 0;
	return strstr(text, "pie_nor_spi") || strstr(text, "mtdparts");
}

/* Steps 2 and 3. buf holds the whole update file, n bytes. On success the
 * image is at *image, *size bytes; otherwise why says what was wrong. */
static int check(unsigned char *buf, long n, unsigned char **image, long *size, const char **why)
{
	static unsigned char opened[crypto_sign_BYTES + MANIFEST];
	unsigned char hash[crypto_hash_BYTES];
	char manifest[MANIFEST + 1], name[40], number[24], want[2 * crypto_hash_BYTES + 2], have[2 * crypto_hash_BYTES + 1];
	unsigned long long mlen = 0;
	unsigned char *img = buf + HEADER;
	long isize = n - HEADER, claimed = 0, zeros;
	uint32_t kernel, ramdisk;
	int i;

	if (memcmp(buf, MAGIC, MAGIC_LEN)) {
		*why = "not an update file";
		return -1;
	}
	if (crypto_sign_open(opened, &mlen, buf + MAGIC_LEN, crypto_sign_BYTES + MANIFEST, update_key) != 0 ||
	    mlen != MANIFEST) {
		*why = "the signature is not the owner's";
		return -1;
	}
	/* from here on only the signed copy of the manifest is read */
	memcpy(manifest, opened, MANIFEST);
	manifest[MANIFEST] = 0;
	zeros = strlen(manifest);
	for (i = zeros; i < MANIFEST; i++)
		if (manifest[i]) {
			*why = "the manifest is not text";
			return -1;
		}
	if (!manifest_value(manifest, "name", name, sizeof(name)) || !manifest_value(manifest, "size", number, sizeof(number)) ||
	    !manifest_value(manifest, "sha512", want, sizeof(want))) {
		*why = "the manifest lacks name, size or sha512";
		return -1;
	}
	snprintf(in_hand, sizeof(in_hand), "%.*s", BOOT_NAME_LEN, name);
	clean(in_hand);
	for (i = 0; number[i] >= '0' && number[i] <= '9' && i < 9; i++)
		claimed = claimed * 10 + (number[i] - '0');
	if (!i || number[i] || claimed != isize || isize < IMAGE_MIN || isize > IMAGE_MAX) {
		*why = "the image is not as long as its manifest says, or not 1 to 12 MB";
		return -1;
	}
	crypto_hash(hash, img, isize);
	for (i = 0; i < crypto_hash_BYTES; i++)
		sprintf(have + 2 * i, "%02x", hash[i]);
	if (strlen(want) != 2 * crypto_hash_BYTES || strcmp(want, have)) {
		*why = "the image does not have its manifest's SHA-512";
		return -1;
	}
	if (memcmp(img, "ANDROID!", 8)) {
		*why = "the image is not a boot image";
		return -1;
	}
	if (strlen(name) < 6 || strlen(name) >= BOOT_NAME_LEN || strncmp(name, "bench", 5) ||
	    strncmp((char *)img + BOOT_NAME, name, BOOT_NAME_LEN)) {
		*why = "the image is not one of ours (its name)";
		return -1;
	}
	kernel = le32(img + BOOT_KERNEL_SIZE);
	ramdisk = le32(img + BOOT_RAMDISK_SIZE);
	if (le32(img + BOOT_PAGE_SIZE) != PAGE || le32(img + BOOT_SECOND_SIZE) != 0 || le32(img + BOOT_KERNEL_ADDR) != KERNEL_ADDR ||
	    kernel == 0 || ramdisk == 0 || kernel > PART_MAX || ramdisk > PART_MAX ||
	    isize != PAGE + (long)((kernel + PAGE - 1) / PAGE * PAGE) + (long)((ramdisk + PAGE - 1) / PAGE * PAGE) + SIGNATURE_AREA) {
		*why = "the image's header is not as our tool writes it";
		return -1;
	}
	if (names_nor(img + BOOT_CMDLINE, BOOT_CMDLINE_LEN) || names_nor(img + BOOT_EXTRA, BOOT_EXTRA_LEN)) {
		*why = "the image's command line names the NOR chip's partitions";
		return -1;
	}
	*image = img;
	*size = isize;
	return 0;
}

/* Step 6. 0 when the partition now holds the image, read back. */
static int write_image(int slot, const unsigned char *image, long size, const char **why)
{
	static unsigned char back[CHUNK];
	char path[300];
	const char *mark = strstr(device_pattern, "%c");
	struct stat st;
	uint64_t room = 0;
	long off;
	int fd;

	strcpy(path, device_pattern);	/* checked in main: it fits and has its %c */
	path[mark - device_pattern] = 'a' + slot;
	strcpy(path + (mark - device_pattern) + 1, mark + 2);
	fd = open(path, O_RDWR);
	if (fd < 0 || fstat(fd, &st) < 0) {
		*why = "the slot's partition does not open";
		if (fd >= 0)
			close(fd);
		return -1;
	}
	if (S_ISBLK(st.st_mode)) {
		if (ioctl(fd, BLKGETSIZE64, &room) < 0 || room < (uint64_t)size) {
			*why = "the image does not fit the slot's partition";
			close(fd);
			return -1;
		}
	} else if (!test_files || !S_ISREG(st.st_mode)) {
		*why = "the slot's partition is not a partition";
		close(fd);
		return -1;
	}
	for (off = 0; off < size;) {
		long want = size - off > CHUNK ? CHUNK : size - off;
		ssize_t w = pwrite(fd, image + off, want, off);

		if (w < 0 && errno == EINTR)
			continue;
		if (w <= 0) {
			*why = "writing the slot failed";
			close(fd);
			return -1;
		}
		off += w;
	}
	if (fsync(fd) < 0) {
		*why = "writing the slot failed (at the end)";
		close(fd);
		return -1;
	}
	/* read back what the storage holds, not what the kernel remembers */
	if (S_ISBLK(st.st_mode) && ioctl(fd, BLKFLSBUF, 0) < 0) {
		*why = "the kernel would not forget its copy of the slot";
		close(fd);
		return -1;
	}
	for (off = 0; off < size;) {
		long want = size - off > CHUNK ? CHUNK : size - off;
		ssize_t r = pread(fd, back, want, off);

		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0 || memcmp(back, image + off, r)) {
			*why = "the slot does not read back as written";
			close(fd);
			return -1;
		}
		off += r;
	}
	close(fd);
	return 0;
}

static void run_restart(void)
{
	pid_t pid = fork();

	if (pid == 0) {
		execl("/system/bin/sh", "sh", "-c", restart_command, (char *)NULL);
		execl("/bin/sh", "sh", "-c", restart_command, (char *)NULL);
		_exit(127);
	}
	if (pid > 0)
		waitpid(pid, NULL, 0);
}

/* Step 8. Does not come back: once a slot is on trial, nothing more is
 * taken up by this start of the camera. */
static void restart_for_good(void)
{
	sync();
	sleep(3);	/* time for whoever sent it to read the state */
	run_restart();
	sleep(RESTART_WAIT_S);
	fprintf(stderr, "otad: still running %d s after the restart command\n", RESTART_WAIT_S);
	if (!test_files) {
		sync();
		reboot(RB_AUTOBOOT);
	}
	for (;;)
		sleep(3600);
}

/* Takes away whatever stands where the incoming file belongs. 0 when the
 * place is free afterwards. */
static int clear_place(const char *path)
{
	struct stat st;

	if (unlink(path) == 0 || errno == ENOENT)
		return 0;
	rmdir(path);
	return lstat(path, &st) < 0 && errno == ENOENT ? 0 : -1;
}

static void handle(void)
{
	struct stat st;
	struct slots s;
	unsigned char *buf = NULL, *image = NULL;
	const char *why = "";
	long n = 0, got = 0, size = 0;
	int fd = open(incoming, O_RDONLY | O_NOFOLLOW | O_NONBLOCK), target;
	char tmp[310];
	FILE *f;

	if (fd < 0) {
		if (errno == ENOENT || errno == ENFILE || errno == EMFILE || errno == ENOMEM || errno == EINTR)
			return;		/* nothing there, or try again in a second */
		in_hand[0] = 0;
		seq++;
		if (clear_place(incoming))
			set_status("failed", "the place for updates is blocked; restart the camera");
		else
			set_status("refused", "the update was not a plain file");
		return;
	}
	in_hand[0] = 0;
	seq++;
	/* step 1 */
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != owner || st.st_nlink != 1 ||
	    st.st_size < HEADER + IMAGE_MIN || st.st_size > HEADER + IMAGE_MAX) {
		close(fd);
		if (clear_place(incoming))
			set_status("failed", "the place for updates is blocked; restart the camera");
		else
			set_status("refused", "the update was not a plain file of a sane size from the control service");
		return;
	}
	set_status("checking", "%s", "");
	n = st.st_size;
	buf = malloc(n);
	while (buf && got < n) {
		ssize_t r = read(fd, buf + got, n - got);

		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		got += r;
	}
	close(fd);
	unlink(incoming);
	if (!buf || got != n) {
		set_status("failed", "%s", buf ? "the update could not be read" : "no memory for the update");
		goto out;
	}
	/* steps 2 and 3 */
	if (check(buf, n, &image, &size, &why)) {
		set_status("refused", "%s", why);
		goto out;
	}
	/* step 3a */
	{
		char running[40];
		long have, offered = build_of(in_hand);

		first_line(version_file, running, sizeof(running));
		clean(running);
		have = build_of(running);
		/* (an image that is running without a number in its name compares
		 * with nothing: there is none such outside the tests) */
		if (have >= 0 && offered < have) {
			if (!pressed()) {
				set_status("refused", "%s is older than the firmware that is running (%s). To go back all the "
					   "same, press the button on the camera once and send it again within five minutes",
					   in_hand, running);
				goto out;
			}
			fprintf(stderr, "otad: %s is older than %s, which is running: accepted, the button was pressed\n",
				in_hand, running);
		}
	}
	/* step 4 */
	if (ask_slots(&s) || s.running < 0) {
		set_status("failed", "the slot record could not be read");
		goto out;
	}
	if (!s.valid || !s.successful[s.running]) {
		set_status("refused", "the image that is running is still on trial itself; try again when it is confirmed");
		goto out;
	}
	target = !s.running;
	/* step 5 */
	if (tell_slots("park", target, 0)) {
		set_status("failed", "slot %c could not be set aside for writing", 'a' + target);
		goto out;
	}
	/* step 6 */
	set_status("writing", "%ld bytes to slot %c", size, 'a' + target);
	if (write_image(target, image, size, &why)) {
		set_status("failed", "%s; slot %c is left marked as holding nothing, the camera carries on with slot %c", why,
			   'a' + target, 'a' + s.running);
		goto out;
	}
	/* step 7 */
	if (tell_slots("try", target, TRIAL_STARTS)) {
		set_status("failed", "the image is in slot %c but the trial could not be set", 'a' + target);
		goto out;
	}
	snprintf(tmp, sizeof(tmp), "%s.new", record_file);
	f = fopen(tmp, "w");
	if (f) {
		fprintf(f, "name=%s\nslot=%c\n", in_hand, 'a' + target);
		if (fclose(f) || rename(tmp, record_file))
			unlink(tmp);
	}
	/* step 8 */
	set_status("restarting", "slot %c holds it and is on trial for %d starts", 'a' + target, TRIAL_STARTS);
	free(buf);
	restart_for_good();
out:
	free(buf);
}

int main(int argc, char **argv)
{
	char path[300], *end, *slash;
	struct stat st;
	const char *mark;
	long id;
	size_t i;
	int n = 0, zero = 1;

	umask(022);
	if (argc != 9 && !(argc == 10 && !strcmp(argv[9], "test-files"))) {
		fprintf(stderr, "usage: otad <incoming file> <owner uid> <status dir> <slotctl program> <device pattern> "
				"<restart command> <record file> <version file> [test-files]\n");
		return 1;
	}
	incoming = argv[1];
	id = strtol(argv[2], &end, 10);
	status_dir = argv[3];
	slotctl = argv[4];
	device_pattern = argv[5];
	restart_command = argv[6];
	record_file = argv[7];
	version_file = argv[8];
	test_files = argc == 10;
	if (getenv("OTAD_PRESSED"))
		pressed_file = getenv("OTAD_PRESSED");
	mark = strstr(device_pattern, "%c");
	for (i = 0; i < sizeof(update_key); i++)
		if (update_key[i])
			zero = 0;
	if (id <= 0 || *end || zero || !mark || strstr(mark + 2, "%") || strlen(device_pattern) >= sizeof(path) ||
	    strlen(incoming) > sizeof(path) - 8 || strlen(status_dir) > sizeof(path) - 16 || !strchr(incoming, '/')) {
		fprintf(stderr, "otad: the owner must be a user other than root, the key must be there, the device pattern "
				"must have one %%c, and the paths must not be long\n");
		return 1;
	}
	owner = id;
	/* our own directory: ours alone, or we do not start */
	mkdir(status_dir, 0755);
	if (lstat(status_dir, &st) < 0 || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || chmod(status_dir, 0755) < 0) {
		fprintf(stderr, "otad: %s is not a directory of ours\n", status_dir);
		return 1;
	}
	snprintf(path, sizeof(path), "%s/log", status_dir);
	unlink(path);
	if (!freopen(path, "a", stderr))	/* appended: watchd cuts a log that grows */
		return 1;
	setvbuf(stderr, NULL, _IOLBF, 0);
	/* the place where the control service puts an update down: made here,
	 * then its own. Nothing left over from before this start is installed. */
	strcpy(path, incoming);
	slash = strrchr(path, '/');
	*slash = 0;
	mkdir(path, 0700);
	if (lstat(path, &st) < 0 || !S_ISDIR(st.st_mode) || (st.st_uid != geteuid() && st.st_uid != owner) ||
	    (geteuid() == 0 && chown(path, owner, owner) < 0) || chmod(path, 0700) < 0) {
		fprintf(stderr, "otad: %s cannot be made the place for updates\n", path);
		return 1;
	}
	snprintf(path, sizeof(path), "%s.part", incoming);
	look_at_last();
	if (clear_place(incoming) | clear_place(path))
		set_status("failed", "the place for updates is blocked; restart the camera");
	else
		set_status("idle", "%s", "");
	for (;;) {
		handle();
		/* a trial ends without us, and the slot record may not have been
		 * readable at the start: look again now and then */
		if ((!strcmp(last_result, "trial") || (last_name[0] && !last_result[0])) && ++n >= 10) {
			char before[sizeof(last_result)];

			n = 0;
			strcpy(before, last_result);
			look_at_last();
			if (strcmp(before, last_result))
				write_status();
		}
		sleep(1);
	}
}
