/*
 * watchd: the camera looks after itself, so that nobody has to pull its plug.
 *
 *   watchd <own dir> <log dir> <settings dir> <wifi list file> <wifi wait file>
 *          <stream state file> <control port> <count file>
 *          <wifi restart command> <service restart command> <restart command>
 *          [test <divisor> <network file>]
 *
 * Three things can go wrong on a camera that hangs on a wall with no cable,
 * and each of them used to need a person:
 *
 *   THE NETWORK. Only when a Wi-Fi network is stored (<wifi list file> exists
 *   and is not empty; a camera that was never given one is left alone). No
 *   address on any network for 5 minutes: Wi-Fi is started again (<wifi
 *   restart command>). Still none 15 minutes after it was lost: the camera
 *   is restarted. While <wifi wait file> exists the Wi-Fi script is pausing
 *   on purpose before it loads the driver (native/wifi-init.sh), and the
 *   time does not count.
 *
 *   THE CONTROL SERVICE. It is asked "GET /info" on its port once a minute.
 *   No answer for 10 minutes: it is started again (<service restart
 *   command>). Still none after 20: the camera is restarted. It is the only
 *   door once maintenance access is off.
 *
 *   THE PICTURE. <stream state file> (written by rtspserve every two seconds)
 *   missing, old, or saying "video=0" for 15 minutes, with privacy off: the
 *   camera is restarted. (The stream script starts the pipeline again by
 *   itself within seconds; this is for a video chip or a USB port that only
 *   a restart brings back.)
 *
 *   THE STORAGE. Once a minute a small piece of the eMMC is read from the
 *   chip itself (not from memory: O_DIRECT, at a place that changes), by a
 *   child process, because a read from storage that has stopped answering
 *   never comes back and cannot be interrupted. A read that fails, or has
 *   not come back after 20 seconds, counts as "down"; down for 5 minutes:
 *   the camera is restarted, at once and by the kernel's own call, with no
 *   program to load and nothing to write (both would wait for the storage).
 *   Seen once, 1 Dec 2026: after a power-up every read failed, the stream
 *   and the control service went on from memory, anything not in memory
 *   hung, and a restart cured it. There is no growing patience here: the
 *   count cannot be written when the storage is gone. "watchd probe" reads
 *   five times and says how it went (to try it on a camera).
 *
 * PATIENCE. A router that is switched off must not make the camera restart
 * every quarter of an hour for ever. <count file> (in a directory of root's,
 * on the storage) holds how many restarts in a row this program has caused:
 * 0 to 4. Each one doubles every "the camera is restarted" time above: 15,
 * 30, 60, 120 minutes, then 4 hours for good. Ten minutes in which nothing
 * is wrong set it back to 0.
 *
 * The setting "watchdog" (a 0 in that file of the settings directory; the
 * control service's PUT /watchdog) switches all of the above off. This does
 * not:
 *
 *   THE LOGS. Our programs write their messages to files in the RAM disk.
 *   Once a minute every plain file "*.log" of root's in <log dir>, and "log"
 *   in the directories of root's given by name below, that has grown past
 *   256 kB is cut back to its newest 128 kB (from a line's start). The
 *   writers have their files open for appending, so they go on at the new
 *   end. Nothing can fill the RAM disk with messages.
 *
 * <own dir>/status tells the control service (GET /health) what it has
 * seen and done, as lines "key=value": watchdog (on, off), network (up,
 * down, unused), service (up, down), picture (up, down, private),
 * storage (up, down), wifi_restarts, service_restarts, logs_trimmed (since the start),
 * restarts_in_a_row (the count), last (the last thing done, with the time
 * since the start), slot (the image slot that is running, from the
 * kernel's command line, which only root can read on this camera), seq.
 * Its own messages go to <own dir>/log.
 *
 * With "test <divisor> <network file>" every time above is divided by the
 * divisor and "has an address" is "the network file exists" (tests on
 * another computer); the storage restart then runs the restart command.
 * $WATCHD_STORAGE names what is read in place of the eMMC. Root (it restarts services and the camera, and cuts
 * root's files); it writes only in its own directory and the count file,
 * and never follows a link. Static, glibc.
 */
#define _GNU_SOURCE	/* O_DIRECT, and the 64-bit file calls: the eMMC is larger than a 32-bit offset reaches */
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define TICK_S 5
#define NET_WIFI_S 300		/* no address this long: Wi-Fi is started again */
#define NET_RESTART_S 900	/* ... this long: the camera is restarted (times the patience) */
#define SERVICE_EVERY_S 60
#define SERVICE_FIRST_S 60	/* the first question, this long after our own start */
#define SERVICE_AGAIN_S 600	/* no answer this long: the service is started again */
#define SERVICE_RESTART_S 1200
#define PICTURE_RESTART_S 900
#define PICTURE_STALE_S 6	/* as in native/ledd.c */
#define GOOD_S 600		/* nothing wrong this long: the count goes back to 0 */
#define COUNT_MAX 4		/* 15 min << 4 = 4 hours */
#define LOG_EVERY_S 60
#define LOG_MAX (256L * 1024)
#define LOG_KEEP (128L * 1024)
#define ANSWER_MS 5000
#define STORAGE_EVERY_S 60
#define STORAGE_WAIT_S 20	/* a read that has not come back by then counts as failed */
#define STORAGE_RESTART_S 300
#define STORAGE_BLOCK 4096

static const char *own_dir, *log_dir, *settings_dir, *wifi_list, *wifi_wait, *stream_state, *count_file;
static const char *wifi_command, *service_command, *restart_command, *network_file;
static int control_port, divisor = 1;
static long wifi_restarts, service_restarts, logs_trimmed, seq;
static char last[160] = "nothing";
static char slot = '?';		/* the image slot that is running: a, b, or not known */
static const char *storage_device = "/dev/block/mmcblk0";
static int storage = 1;		/* does the storage answer? (assumed until a read says otherwise) */
static pid_t probe_pid;		/* the child that is reading, or 0 */
static long long probe_started, next_probe;
static unsigned long probe_round;
static const char *const extra_logs[] = { "/tmp/otad/log", "/tmp/wifid/log" };

static long long now_s(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec;
}

static long scaled(long seconds)
{
	long v = seconds / divisor;

	return v > 0 ? v : 1;
}

static void say(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

static void say(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(last, sizeof(last), fmt, ap);
	va_end(ap);
	fprintf(stderr, "watchd: at %lld s: %s\n", now_s(), last);
}

/* A small whole number in a file; fallback when it is not there or not one. */
static long number_in(const char *path, long fallback, long max)
{
	char text[24], *end;
	int fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW);
	ssize_t n;
	long v;

	if (fd < 0)
		return fallback;
	n = read(fd, text, sizeof(text) - 1);
	close(fd);
	if (n <= 0)
		return fallback;
	text[n] = 0;
	v = strtol(text, &end, 10);
	return end == text || v < 0 || v > max ? fallback : v;
}

static long setting(const char *name, long fallback, long max)
{
	char path[300];

	snprintf(path, sizeof(path), "%s/%s", settings_dir, name);
	return number_in(path, fallback, max);
}

/* The count file is root's own, in a directory only root writes. */
static void write_count(long c)
{
	char tmp[300], text[16];
	int fd, n = snprintf(text, sizeof(text), "%ld\n", c);

	snprintf(tmp, sizeof(tmp), "%s.new", count_file);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	if (fd < 0)
		return;
	if (write(fd, text, n) != n || fsync(fd) < 0) {
		close(fd);
		unlink(tmp);
		return;
	}
	close(fd);
	rename(tmp, count_file);
	sync();
}

static void run(const char *command)
{
	pid_t pid = fork();

	if (pid == 0) {
		execl("/system/bin/sh", "sh", "-c", command, (char *)NULL);
		execl("/bin/sh", "sh", "-c", command, (char *)NULL);
		_exit(127);
	}
	if (pid > 0)
		waitpid(pid, NULL, 0);
}

/* Is this a Wi-Fi interface that is not joined to a network just now? The
 * address proves nothing there: the DHCP client is told to ignore the link
 * and keeps the address when the access point is gone. The kernel's own
 * word for "joined, keys agreed" is the operating state "up"; without it
 * the state is "dormant" or "down". (Seen 1 Dec 2026, the first day Wi-Fi
 * ran: disconnected, with the address of an hour before still in place.) */
static int wifi_not_joined(const char *name)
{
	char path[96], state[16] = "";
	struct stat st;
	FILE *f;

	snprintf(path, sizeof(path), "/sys/class/net/%.20s/wireless", name);
	if (stat(path, &st) < 0)
		return 0;	/* not Wi-Fi */
	snprintf(path, sizeof(path), "/sys/class/net/%.20s/operstate", name);
	f = fopen(path, "r");
	if (!f)
		return 0;	/* cannot tell: the address counts, as before */
	if (!fgets(state, sizeof(state), f))
		state[0] = 0;
	fclose(f);
	return strncmp(state, "up", 2) != 0;
}

/* Has any interface an IPv4 address that is not loopback or link-local, on
 * a link that is there? */
static int on_a_network(void)
{
	struct ifaddrs *list, *i;
	int yes = 0;

	if (network_file)
		return access(network_file, F_OK) == 0;
	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;

		if (!a || a->sin_family != AF_INET || !(i->ifa_flags & IFF_UP) || (i->ifa_flags & IFF_LOOPBACK))
			continue;
		if ((ntohl(a->sin_addr.s_addr) >> 16) == 0xa9fe)
			continue;
		if (i->ifa_name && wifi_not_joined(i->ifa_name))
			continue;
		yes = 1;
	}
	freeifaddrs(list);
	return yes;
}

static int wifi_stored(void)
{
	struct stat st;

	return stat(wifi_list, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0;
}

/* Does the control service answer? Any HTTP answer will do: it is asked for
 * the one thing it tells everybody. */
static int service_answers(void)
{
	static const char ask[] = "GET /info HTTP/1.0\r\n\r\n";
	struct sockaddr_in a;
	struct pollfd p;
	char answer[16];
	int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0), ok = 0;
	size_t got = 0;
	long long until;

	if (fd < 0)
		return 0;
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(control_port);
	a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
	if (connect(fd, (struct sockaddr *)&a, sizeof(a)) < 0 && errno != EINPROGRESS) {
		close(fd);
		return 0;
	}
	p.fd = fd;
	p.events = POLLOUT;
	if (poll(&p, 1, ANSWER_MS) == 1 && (p.revents & POLLOUT) && !(p.revents & (POLLERR | POLLHUP)) &&
	    write(fd, ask, sizeof(ask) - 1) == (ssize_t)sizeof(ask) - 1) {
		until = now_s() + ANSWER_MS / 1000 + 1;
		p.events = POLLIN;
		while (got < 7 && now_s() < until && poll(&p, 1, 1000) >= 0) {
			ssize_t n = read(fd, answer + got, 7 - got);

			if (n > 0)
				got += n;
			else if (n == 0 || (errno != EAGAIN && errno != EINTR))
				break;
		}
		ok = got == 7 && !memcmp(answer, "HTTP/1.", 7);
	}
	close(fd);
	return ok;
}

/* 1 a picture is arriving, 0 it is not, -1 privacy (nothing to expect). */
static int picture_arrives(void)
{
	char text[128], *v;
	struct stat st;
	struct timespec t;
	ssize_t n;
	int fd;

	if (setting("privacy", 0, 1) == 1)
		return -1;
	fd = open(stream_state, O_RDONLY | O_NONBLOCK | O_NOFOLLOW);
	if (fd < 0)
		return 0;
	n = fstat(fd, &st) == 0 ? read(fd, text, sizeof(text) - 1) : -1;
	close(fd);
	if (n <= 0)
		return 0;
	text[n] = 0;
	clock_gettime(CLOCK_REALTIME, &t);
	/* the wall clock may be set while we run: an age that makes no sense is not "old" */
	if (t.tv_sec - st.st_mtime > PICTURE_STALE_S && t.tv_sec - st.st_mtime < 86400)
		return 0;
	v = strstr(text, "video=");
	return v && v[6] == '1';
}

/* Cut one log back to its newest part. Only a plain file of root's, opened
 * without following a link. */
static void trim(const char *path)
{
	static char keep[LOG_KEEP];
	struct stat st;
	int fd = open(path, O_RDWR | O_APPEND | O_NONBLOCK | O_NOFOLLOW);
	ssize_t n;
	char *from;

	if (fd < 0)
		return;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || st.st_nlink != 1 || st.st_size <= LOG_MAX) {
		close(fd);
		return;
	}
	n = pread(fd, keep, LOG_KEEP, st.st_size - LOG_KEEP);
	if (n > 0) {
		from = memchr(keep, '\n', n);
		from = from && from + 1 < keep + n ? from + 1 : keep;
		if (ftruncate(fd, 0) == 0) {
			/* appended: a line the writer puts in between is not written over */
			if (write(fd, from, keep + n - from) < 0)
				fprintf(stderr, "watchd: could not put the end of %s back (%s)\n", path, strerror(errno));
			logs_trimmed++;
			fprintf(stderr, "watchd: %s had %ld bytes: cut back to its newest %ld\n", path, (long)st.st_size,
				(long)(keep + n - from));
		}
	}
	close(fd);
}

static void trim_logs(void)
{
	char path[400];
	struct dirent *e;
	DIR *d = opendir(log_dir);
	size_t i, len;

	if (d) {
		while ((e = readdir(d))) {
			len = strlen(e->d_name);
			if (len < 5 || len > 80 || strcmp(e->d_name + len - 4, ".log"))
				continue;
			snprintf(path, sizeof(path), "%s/%s", log_dir, e->d_name);
			trim(path);
		}
		closedir(d);
	}
	for (i = 0; i < sizeof(extra_logs) / sizeof(extra_logs[0]); i++)
		trim(extra_logs[i]);
	snprintf(path, sizeof(path), "%s/log", own_dir);
	trim(path);
}

/* One block from the storage itself. O_DIRECT keeps the kernel from
 * answering out of memory (a plain file in a test does not take it: then
 * without). 0: read; otherwise the error. May never come back. */
static int read_storage(unsigned long round)
{
	int fd = open(storage_device, O_RDONLY | O_DIRECT | O_LARGEFILE);
	off64_t size, blocks;
	void *buf = NULL;
	ssize_t n;

	if (fd < 0 && errno == EINVAL)
		fd = open(storage_device, O_RDONLY | O_LARGEFILE);
	if (fd < 0)
		return errno ? errno : EIO;
	size = lseek64(fd, 0, SEEK_END);
	if (size < 0) {
		int e = errno;

		close(fd);
		return e ? e : EIO;
	}
	blocks = size / STORAGE_BLOCK;
	if (blocks < 1 || posix_memalign(&buf, STORAGE_BLOCK, STORAGE_BLOCK)) {
		close(fd);
		return ENODATA;
	}
	/* another place each time, all over the chip */
	n = pread64(fd, buf, STORAGE_BLOCK, (off64_t)((round * 7919UL) % (unsigned long)blocks) * STORAGE_BLOCK);
	close(fd);
	free(buf);
	if (n == STORAGE_BLOCK)
		return 0;
	return n < 0 && errno ? errno : EIO;
}

/* Starts a read when one is due and looks how the last one went, without
 * ever waiting for it. A child that hangs in its read stays there (it
 * cannot be ended); no other is started while it does. */
static void look_at_storage(long long now)
{
	if (probe_pid > 0) {
		int status;

		if (waitpid(probe_pid, &status, WNOHANG) == probe_pid) {
			int ok = WIFEXITED(status) && WEXITSTATUS(status) == 0;

			if (!ok && storage)
				say("the storage did not give a block (%s)",
				    WIFEXITED(status) ? strerror(WEXITSTATUS(status)) : "the read ended badly");
			else if (ok && !storage)
				say("the storage answers again");
			storage = ok;
			probe_pid = 0;
		} else if (storage && now - probe_started >= scaled(STORAGE_WAIT_S)) {
			say("a read from the storage has not come back in %lld s", now - probe_started);
			storage = 0;
		}
		return;
	}
	if (now >= next_probe) {
		pid_t pid = fork();

		next_probe = now + scaled(STORAGE_EVERY_S);
		if (pid == 0) {
			int e = read_storage(probe_round);

			_exit(e == 0 ? 0 : e > 0 && e < 126 ? e : 125);
		}
		if (pid > 0) {
			probe_pid = pid;
			probe_started = now;
			probe_round++;
		}
	}
}

static void write_status(int on, int network, int service, int picture, long count)
{
	static const char *const three[] = { "private", "down", "up" };
	char tmp[300], path[300];
	FILE *f;
	int fd;

	snprintf(tmp, sizeof(tmp), "%s/status.new", own_dir);
	snprintf(path, sizeof(path), "%s/status", own_dir);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0644);
	f = fd >= 0 ? fdopen(fd, "w") : NULL;
	if (!f) {
		if (fd >= 0)
			close(fd);
		return;
	}
	fprintf(f, "watchdog=%s\nnetwork=%s\nservice=%s\npicture=%s\nstorage=%s\nwifi_restarts=%ld\nservice_restarts=%ld\n"
		   "logs_trimmed=%ld\nrestarts_in_a_row=%ld\nlast=%s\nslot=%c\nseq=%ld\n",
		on ? "on" : "off", network < 0 ? "unused" : network ? "up" : "down", service ? "up" : "down",
		three[picture + 1], storage ? "up" : "down", wifi_restarts, service_restarts, logs_trimmed, count, last, slot,
		++seq);
	fclose(f);
	rename(tmp, path);
}

/* The camera is restarted: the count goes up first, so that the next time
 * takes twice as long. */
static void restart_camera(long count, const char *why, int on, int network, int service, int picture)
{
	say("RESTARTING THE CAMERA: %s", why);
	if (count < COUNT_MAX)
		write_count(count + 1);
	write_status(on, network, service, picture, count < COUNT_MAX ? count + 1 : count);
	sync();
	run(restart_command);
	/* a restart command that returns (a test, or one that takes its time) */
	sleep(scaled(60));
}

/* The storage does not answer: restart now. Not through restart_camera():
 * the count file, sync() and a shell from the storage would each wait for
 * what is gone. The kernel's own call needs none of them. */
static void restart_for_storage(long long lost_for, int on, int network, int service, int picture, long count)
{
	say("RESTARTING THE CAMERA: the storage has not answered for %lld s", lost_for);
	write_status(on, network, service, picture, count);
	if (divisor > 1)
		run(restart_command);	/* a test */
	else
		reboot(RB_AUTOBOOT);
	sleep(scaled(60));
}

int main(int argc, char **argv)
{
	long long start, net_lost = -1, service_lost = -1, picture_lost = -1, good_since = -1, storage_lost = -1;
	long long next_logs = 0, next_service;
	int wifi_done = 0, service_done = 0, service = 1;
	char path[300];

	if (getenv("WATCHD_STORAGE"))
		storage_device = getenv("WATCHD_STORAGE");
	if (argc == 2 && !strcmp(argv[1], "probe")) {
		unsigned long i;
		int bad = 0;

		for (i = 0; i < 5; i++) {
			int e = read_storage(i);

			printf("read %lu of %s: %s\n", i + 1, storage_device, e ? strerror(e) : "a block");
			bad += e != 0;
		}
		return bad != 0;
	}
	if (argc != 12 && argc != 15) {
		fprintf(stderr, "usage: watchd probe | watchd <own dir> <log dir> <settings dir> <wifi list file> <wifi wait file> "
				"<stream state file> <control port> <count file> <wifi restart command> "
				"<service restart command> <restart command> [test <divisor> <network file>]\n");
		return 1;
	}
	own_dir = argv[1];
	log_dir = argv[2];
	settings_dir = argv[3];
	wifi_list = argv[4];
	wifi_wait = argv[5];
	stream_state = argv[6];
	control_port = atoi(argv[7]);
	count_file = argv[8];
	wifi_command = argv[9];
	service_command = argv[10];
	restart_command = argv[11];
	if (argc == 15) {
		if (strcmp(argv[12], "test") || atoi(argv[13]) < 1) {
			fprintf(stderr, "watchd: the last three arguments are: test <divisor> <network file>\n");
			return 1;
		}
		divisor = atoi(argv[13]);
		network_file = argv[14];
	}
	if (strlen(own_dir) > 200 || strlen(log_dir) > 200 || strlen(settings_dir) > 200 || strlen(count_file) > 200 ||
	    control_port < 1 || control_port > 65535) {
		fprintf(stderr, "watchd: a path is too long, or the port is not one\n");
		return 1;
	}
	umask(022);
	mkdir(own_dir, 0755);
	chmod(own_dir, 0755);
	snprintf(path, sizeof(path), "%s/log", own_dir);
	unlink(path);
	{
		int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_APPEND | O_NOFOLLOW, 0644);

		if (fd >= 0 && fd != 2) {
			dup2(fd, 2);
			close(fd);
		}
	}
	setvbuf(stderr, NULL, _IOLBF, 0);
	start = now_s();
	/* the control service is started at the same moment as this program: it
	 * is not asked before it can have opened its port */
	next_service = start + scaled(SERVICE_FIRST_S);
	{
		static const char key[] = "androidboot.slot_suffix=_";
		char line[1200] = "", *s;
		FILE *f = fopen("/proc/cmdline", "r");

		if (f) {
			if (!fgets(line, sizeof(line), f))
				line[0] = 0;
			fclose(f);
		}
		s = strstr(line, key);
		if (s && (s[sizeof(key) - 1] == 'a' || s[sizeof(key) - 1] == 'b'))
			slot = s[sizeof(key) - 1];
	}
	fprintf(stderr, "watchd: watching the network, the control service on port %d, the picture and the logs%s\n",
		control_port, divisor > 1 ? " (test: times shortened)" : "");

	for (;;) {
		long long now = now_s();
		long count = number_in(count_file, 0, COUNT_MAX);
		int on = setting("watchdog", 1, 1) != 0;
		int network = !wifi_stored() ? -1 : on_a_network();
		int picture = picture_arrives();
		int waiting = access(wifi_wait, F_OK) == 0;

		if (now >= next_service) {
			service = service_answers();
			next_service = now + scaled(SERVICE_EVERY_S);
		}
		if (now >= next_logs) {
			trim_logs();
			next_logs = now + scaled(LOG_EVERY_S);
		}
		look_at_storage(now);
		if (storage)
			storage_lost = -1;
		else if (storage_lost < 0)
			storage_lost = now;
		if (on && storage_lost >= 0 && now - storage_lost >= scaled(STORAGE_RESTART_S)) {
			restart_for_storage(now - storage_lost, on, network, service, picture, count);
			/* (still here: a test, or a restart that did not happen) */
			storage_lost = -1;
		}

		/* the network */
		if (network != 0 || waiting) {
			net_lost = -1;
			wifi_done = 0;
		} else if (net_lost < 0) {
			net_lost = now;
		}
		/* the control service */
		if (service) {
			service_lost = -1;
			service_done = 0;
		} else if (service_lost < 0) {
			service_lost = now;
		}
		/* the picture */
		if (picture != 0)
			picture_lost = -1;
		else if (picture_lost < 0)
			picture_lost = now;

		if (net_lost < 0 && service_lost < 0 && picture_lost < 0) {
			if (good_since < 0)
				good_since = now;
			if (count > 0 && now - good_since >= scaled(GOOD_S)) {
				write_count(0);
				say("nothing wrong for %ld s: patience back to normal", scaled(GOOD_S));
			}
		} else {
			good_since = -1;
		}

		if (on) {
			if (net_lost >= 0 && !wifi_done && now - net_lost >= scaled(NET_WIFI_S)) {
				wifi_done = 1;
				wifi_restarts++;
				say("no network address for %lld s: starting Wi-Fi again", now - net_lost);
				run(wifi_command);
			}
			if (service_lost >= 0 && !service_done && now - service_lost >= scaled(SERVICE_AGAIN_S)) {
				service_done = 1;
				service_restarts++;
				say("the control service has not answered for %lld s: starting it again", now - service_lost);
				run(service_command);
			}
			if (net_lost >= 0 && now - net_lost >= scaled(NET_RESTART_S) << count) {
				restart_camera(count, "no network address", on, network, service, picture);
				/* (still here: a test, or a restart that did not happen) */
				net_lost = -1;
				wifi_done = 0;
			} else if (service_lost >= 0 && now - service_lost >= scaled(SERVICE_RESTART_S) << count) {
				restart_camera(count, "the control service does not answer", on, network, service, picture);
				service_lost = -1;
				service_done = 0;
			} else if (picture_lost >= 0 && now - picture_lost >= scaled(PICTURE_RESTART_S) << count &&
				   now - start >= scaled(PICTURE_RESTART_S)) {
				restart_camera(count, "no picture", on, network, service, picture);
				picture_lost = -1;
			}
		}
		write_status(on, network, service, picture, number_in(count_file, 0, COUNT_MAX));
		sleep(divisor > 1 ? 1 : TICK_S);
	}
}
