/*
 * wifid: keeps the camera's list of Wi-Fi networks, and says how Wi-Fi is.
 *
 *   wifid <request file> <request owner's user id> <wifi dir> <status dir>
 *         <apply command> <wpa_cli program> [<wifi user id>]
 *
 * The camera remembers up to four Wi-Fi networks and joins whichever of them
 * is there (the one stored last is preferred). That is what lets a network
 * be changed without a cable: the new one is ADDED while the camera is still
 * reachable over the old one (or over the cable, or over a phone's hotspot
 * that was stored for the purpose), and the old one is taken away later, if
 * at all.
 *
 * The rules that keep a camera without a cable from being cut off:
 *   - Adding never takes anything away. A name that is already stored, sent
 *     again with ANOTHER key (a changed password, or a typing mistake), is
 *     stored as a second entry beside the first; wpa_supplicant tries both.
 *     Only the very same name and key again just moves that entry to the
 *     front.
 *   - "remove <name>" takes away ONE entry of that name: one the camera is
 *     not connected through if there is a choice, else the older.
 *   - The entry the camera is connected through, and the last entry of all,
 *     are not taken away unless there is another way in (an address on an
 *     interface that is not Wi-Fi: the cable).
 *   - A fifth entry is refused: take one away first.
 *
 * The control service (native/speakd.c, not root) takes a request from
 * somebody with the camera's login, sealed on the way (the name and key of a
 * network are nobody else's business), and puts it down as <request file>,
 * one line:
 *
 *   add <network name, hexadecimal> <WPA2 key, 64 hexadecimal digits> [<country, two letters>]
 *   remove <network name, hexadecimal>
 *
 * The key is the 256-bit key WPA2 uses (PBKDF2 of the password and the
 * name, worked out by whoever sends it): the password itself never reaches
 * the camera. This program, root, checks the line, rewrites
 * <wifi dir>/networks (its own list) and <wifi dir>/wpa.conf (for
 * wpa_supplicant), says what became of the request, and two seconds later
 * runs "<apply command> on" (or "off" when nothing is stored any more),
 * which starts Wi-Fi or has the running wpa_supplicant read the list again
 * (native/wifi-apply.sh). The two seconds are for whoever asked over Wi-Fi
 * to read the answer before the link is taken down and up again.
 *
 * <wifi dir> is ours: made here, owned by root, readable by the wifi
 * user's group (wpa_supplicant runs as that user and only READS wpa.conf);
 * its subdirectory "sockets" is the wifi user's, for wpa_supplicant's
 * control socket. Nothing in a directory that another user can write is
 * ever opened by name here.
 *
 * <status dir>/status, "key=value" lines, for the control service:
 *   seq      requests handled since the start
 *   result   what became of the last one: "stored", "removed", or why not
 *   count    entries stored; ssid0 .. ssid3 their names (hexadecimal),
 *            preferred first. Keys are never shown.
 *   country  the country code in use, if any
 *   state    off (no wlan0, or wpa_supplicant not answering), or what
 *            wpa_supplicant says: scanning, associating, completed, ...
 *   current  which entry it is connected through (0 .. 3), or nothing
 *   address  the address on wlan0, signal the received strength in dBm
 *
 * $WIFID_NO_CABLE (for tests) makes it behave as if there were no other way
 * in. Root. Static, glibc.
 */
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define NETWORKS_MAX 4
#define SSID_MAX 32		/* bytes */
#define PSK_HEX 64
#define LINE_MAX_ 200
#define LOOK_EVERY_S 5		/* how often wpa_supplicant is asked how it is */
#define RUN_LIMIT_S 15		/* a program we run gets this long */
#define ANSWER_FIRST_S 2	/* between saying "stored" and touching the link */
#define LIST_MAX 2048		/* our list file is far smaller than this */
#define WIFI_INTERFACE "wlan0"

struct network {
	char ssid[2 * SSID_MAX + 1];	/* hexadecimal, lower case */
	char psk[PSK_HEX + 1];
};

static const char *request_file, *wifi_dir, *status_dir, *apply_command, *wpa_cli;
static uid_t request_owner;
static int wifi_uid = 1010;	/* Android's "wifi" user: wpa_supplicant runs as it */
static struct network nets[NETWORKS_MAX];
static int count;
static char country[3];
static unsigned int seq;
static char result[120] = "";
static char w_state[24] = "off", w_address[40] = "";
static int w_current = -1, w_signal, w_has_signal;
static int blocked;		/* something that is not a request sits in the request's place */

static int is_hex(const char *s, size_t min_digits, size_t max_digits)
{
	size_t n = strlen(s), i;

	if (n < min_digits || n > max_digits || n % 2)
		return 0;
	for (i = 0; i < n; i++)
		if (!isxdigit((unsigned char)s[i]))
			return 0;
	return 1;
}

static void lower(char *s)
{
	for (; *s; s++)
		*s = tolower((unsigned char)*s);
}

/* Writes "<name>.new" in our directory. 0 when that worked. */
static int put_new(const char *name, const char *text, mode_t mode, int for_wifi_group)
{
	char tmp[320];
	size_t len = strlen(text);
	int fd;

	snprintf(tmp, sizeof(tmp), "%s/%s.new", wifi_dir, name);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	if (fd < 0)
		return -1;
	if (write(fd, text, len) != (ssize_t)len || fchmod(fd, mode) < 0 ||
	    (for_wifi_group && geteuid() == 0 && fchown(fd, 0, wifi_uid) < 0) || fsync(fd) < 0) {
		close(fd);
		unlink(tmp);
		return -1;
	}
	if (close(fd) < 0) {
		unlink(tmp);
		return -1;
	}
	return 0;
}

static int move_new(const char *name)
{
	char path[300], tmp[320];

	snprintf(path, sizeof(path), "%s/%s", wifi_dir, name);
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	return rename(tmp, path);
}

static void drop_new(const char *name)
{
	char tmp[320];

	snprintf(tmp, sizeof(tmp), "%s/%s.new", wifi_dir, name);
	unlink(tmp);
}

/* Reads our list. 1 when a list file was there (even an empty one). */
static int load(void)
{
	static char text[LIST_MAX + 1];
	char path[300], a[LINE_MAX_], b[LINE_MAX_], *line, *next;
	struct stat st;
	ssize_t n;
	int fd;

	count = 0;
	country[0] = 0;
	snprintf(path, sizeof(path), "%s/networks", wifi_dir);
	fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0)
		return 0;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != geteuid() || st.st_size > LIST_MAX) {
		close(fd);
		fprintf(stderr, "wifid: %s is not a list of ours: not read\n", path);
		return 0;
	}
	n = read(fd, text, LIST_MAX);
	close(fd);
	if (n < 0)
		return 0;
	text[n] = 0;
	for (line = text; line && *line; line = next) {
		next = strchr(line, '\n');
		if (next)
			*next++ = 0;
		if (sscanf(line, "country %2s", a) == 1 && isupper((unsigned char)a[0]) && isupper((unsigned char)a[1])) {
			strcpy(country, a);
		} else if (count < NETWORKS_MAX && sscanf(line, "%199s %199s", a, b) == 2 && is_hex(a, 2, 2 * SSID_MAX) &&
			   is_hex(b, PSK_HEX, PSK_HEX)) {
			lower(a);
			lower(b);
			strcpy(nets[count].ssid, a);
			strcpy(nets[count].psk, b);
			count++;
		}
	}
	memset(text, 0, sizeof(text));
	return 1;
}

/* Our list and wpa_supplicant's file, both from what is in memory: both
 * written beside their places first, then both moved, then the directory
 * made durable. Only then is a network "stored". */
static int save(void)
{
	static char list[LIST_MAX], conf[LIST_MAX];
	char path[300];
	size_t n = 0;
	int i, dir, ok;

	list[0] = conf[0] = 0;
	if (country[0])
		n += snprintf(list + n, sizeof(list) - n, "country %s\n", country);
	for (i = 0; i < count; i++)
		n += snprintf(list + n, sizeof(list) - n, "%s %s\n", nets[i].ssid, nets[i].psk);
	n = snprintf(conf, sizeof(conf), "ctrl_interface=%s/sockets\nupdate_config=0\np2p_disabled=1\n", wifi_dir);
	if (country[0])
		n += snprintf(conf + n, sizeof(conf) - n, "country=%s\n", country);
	for (i = 0; i < count; i++)
		n += snprintf(conf + n, sizeof(conf) - n,
			      "network={\n\tssid=%s\n\tscan_ssid=1\n\tkey_mgmt=WPA-PSK\n\tpsk=%s\n\tpriority=%d\n}\n",
			      nets[i].ssid, nets[i].psk, NETWORKS_MAX - i);
	ok = put_new("networks", list, 0600, 0) == 0 && (!count || put_new("wpa.conf", conf, 0640, 1) == 0);
	memset(list, 0, sizeof(list));
	memset(conf, 0, sizeof(conf));
	if (!ok) {
		drop_new("networks");
		drop_new("wpa.conf");
		return -1;
	}
	snprintf(path, sizeof(path), "%s/wpa.conf", wifi_dir);
	if (count ? move_new("wpa.conf") < 0 : (unlink(path) < 0 && errno != ENOENT)) {
		drop_new("networks");
		drop_new("wpa.conf");
		return -1;
	}
	if (move_new("networks") < 0) {
		drop_new("networks");
		return -1;
	}
	dir = open(wifi_dir, O_RDONLY);
	if (dir >= 0) {
		fsync(dir);
		close(dir);
	}
	return 0;
}

static void write_status(void)
{
	char path[300], tmp[310];
	FILE *f;
	int fd, i;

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
	fprintf(f, "seq=%u\nresult=%s\ncount=%d\ncountry=%s\nstate=%s\naddress=%s\n", seq, result, count, country, w_state,
		w_address);
	if (w_current >= 0)
		fprintf(f, "current=%d\n", w_current);
	if (w_has_signal)
		fprintf(f, "signal=%d\n", w_signal);
	for (i = 0; i < count; i++)
		fprintf(f, "ssid%d=%s\n", i, nets[i].ssid);
	if (fclose(f) || rename(tmp, path))
		unlink(tmp);
}

/* Runs a program and gives its output; -1 when it could not be run, said
 * no, or took longer than it is given. */
static int run(char *const argv[], char *out, size_t outsz)
{
	int fds[2], status, late = 0;
	struct timespec t;
	time_t deadline;
	size_t got = 0;
	pid_t pid, w;

	if (out)
		out[0] = 0;
	if (pipe(fds) < 0)
		return -1;
	pid = fork();
	if (pid < 0) {
		close(fds[0]);
		close(fds[1]);
		return -1;
	}
	if (pid == 0) {
		int null = open("/dev/null", O_RDWR);

		dup2(fds[1], 1);
		if (null >= 0) {
			dup2(null, 0);
			dup2(null, 2);
		}
		close(fds[0]);
		close(fds[1]);
		alarm(RUN_LIMIT_S);	/* outlasts the exec: a program that hangs is ended */
		execv(argv[0], argv);
		_exit(127);
	}
	close(fds[1]);
	clock_gettime(CLOCK_MONOTONIC, &t);
	deadline = t.tv_sec + RUN_LIMIT_S;
	for (;;) {
		struct pollfd p = { fds[0], POLLIN, 0 };
		char skip[256];
		ssize_t r;
		int ready;

		clock_gettime(CLOCK_MONOTONIC, &t);
		if (t.tv_sec >= deadline) {
			late = 1;
			break;
		}
		ready = poll(&p, 1, (int)(deadline - t.tv_sec) * 1000);
		if (ready < 0 && errno == EINTR)
			continue;
		if (ready <= 0) {
			late = 1;
			break;
		}
		r = out && got + 1 < outsz ? read(fds[0], out + got, outsz - 1 - got) : read(fds[0], skip, sizeof(skip));
		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		if (out && got + 1 < outsz)
			got += r;
	}
	if (out)
		out[got] = 0;
	close(fds[0]);
	/* out of time: the program is ended; whatever it started and left
	 * holding the pipe is no longer waited for */
	if (late)
		kill(pid, SIGKILL);
	do
		w = waitpid(pid, &status, 0);
	while (w < 0 && errno == EINTR);
	if (late || w != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
		return -1;
	return 0;
}

/* The value of "key=" in lines of text, or "" */
static void value_of(const char *text, const char *key, char *out, size_t outsz)
{
	size_t klen = strlen(key), n;
	const char *p = text;

	out[0] = 0;
	while (p && *p) {
		const char *eol = strchr(p, '\n');

		n = eol ? (size_t)(eol - p) : strlen(p);
		if (n > klen && !strncmp(p, key, klen) && p[klen] == '=') {
			n -= klen + 1;
			if (n >= outsz)
				n = outsz - 1;
			memcpy(out, p + klen + 1, n);
			out[n] = 0;
			return;
		}
		p = eol ? eol + 1 : NULL;
	}
}

/* Asks wpa_supplicant how it is. 1 when what the status file says changed. */
static int look(void)
{
	char sockets[300], text[1500], v[64], state[sizeof(w_state)] = "off", address[sizeof(w_address)] = "";
	char *status_argv[] = { (char *)wpa_cli, "-p", sockets, "-i", WIFI_INTERFACE, "status", NULL };
	char *signal_argv[] = { (char *)wpa_cli, "-p", sockets, "-i", WIFI_INTERFACE, "signal_poll", NULL };
	int current = -1, sig = 0, has_signal = 0, changed;
	size_t i;

	snprintf(sockets, sizeof(sockets), "%s/sockets", wifi_dir);
	if (count && run(status_argv, text, sizeof(text)) == 0) {
		value_of(text, "wpa_state", v, sizeof(v));
		if (v[0]) {
			lower(v);
			for (i = 0; v[i]; i++)
				if (!islower((unsigned char)v[i]) && !isdigit((unsigned char)v[i]) && v[i] != '_')
					v[i] = '_';
			snprintf(state, sizeof(state), "%.20s", v);
		}
		if (!strcmp(state, "completed")) {
			value_of(text, "id", v, sizeof(v));
			if (isdigit((unsigned char)v[0]) && !v[1] && v[0] - '0' < count)
				current = v[0] - '0';
			value_of(text, "ip_address", v, sizeof(v));
			for (i = 0; v[i]; i++)
				if (!isdigit((unsigned char)v[i]) && v[i] != '.')
					v[0] = 0;
			snprintf(address, sizeof(address), "%.20s", v);
			if (run(signal_argv, text, sizeof(text)) == 0) {
				value_of(text, "RSSI", v, sizeof(v));
				if (v[0] == '-' && isdigit((unsigned char)v[1])) {
					sig = atoi(v);
					has_signal = sig <= 0 && sig >= -120;
				}
			}
		}
	}
	changed = strcmp(state, w_state) || strcmp(address, w_address) || current != w_current || has_signal != w_has_signal ||
		  (has_signal && sig != w_signal);
	strcpy(w_state, state);
	strcpy(w_address, address);
	w_current = current;
	w_signal = sig;
	w_has_signal = has_signal;
	return changed;
}

/* Is there a way to the camera that is not Wi-Fi: an address, other than a
 * self-given one, on another interface (the cable)? */
static int other_way_in(void)
{
	struct ifaddrs *list, *i;
	int yes = 0;

	if (getenv("WIFID_NO_CABLE"))
		return 0;
	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;

		if (!a || a->sin_family != AF_INET || !(i->ifa_flags & IFF_UP) || (i->ifa_flags & IFF_LOOPBACK) ||
		    !strcmp(i->ifa_name, WIFI_INTERFACE))
			continue;
		if ((ntohl(a->sin_addr.s_addr) >> 16) != 0xa9fe)
			yes = 1;
	}
	freeifaddrs(list);
	return yes;
}

static void apply(int on)
{
	char cmd[400];
	char *argv[] = { "/system/bin/sh", "-c", cmd, NULL };
	char *argv2[] = { "/bin/sh", "-c", cmd, NULL };

	snprintf(cmd, sizeof(cmd), "%s %s", apply_command, on ? "on" : "off");
	if (run(access(argv[0], X_OK) == 0 ? argv : argv2, NULL, 0) < 0)
		fprintf(stderr, "wifid: \"%s\" did not go well\n", cmd);
}

static void say(const char *fmt, ...) __attribute__((format(printf, 1, 2)));

static void say(const char *fmt, ...)
{
	va_list ap;

	va_start(ap, fmt);
	vsnprintf(result, sizeof(result), fmt, ap);
	va_end(ap);
	fprintf(stderr, "wifid: request %u: %s\n", seq, result);
}

/* Something sits where a request belongs and is not one. Take it away; if it
 * will not go, say so once and not again. */
static void not_a_request(void)
{
	struct stat st;

	if (unlink(request_file) < 0)
		rmdir(request_file);
	if (lstat(request_file, &st) < 0) {
		blocked = 0;
		seq++;
		say("not a request from the control service");
	} else if (!blocked) {
		blocked = 1;
		seq++;
		say("the place for requests is blocked");
	} else {
		return;
	}
	look();
	write_status();
}

static void handle(void)
{
	char line[LINE_MAX_ + 1], verb[8] = "", a[LINE_MAX_] = "", b[LINE_MAX_] = "", c[LINE_MAX_] = "", more[2] = "";
	struct network old[NETWORKS_MAX];
	struct stat st;
	char old_country[3];
	ssize_t n;
	int fd = open(request_file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK), i, at = -1, old_count, fields, change = -1;

	if (fd < 0) {
		if (errno == ENOENT)
			blocked = 0;
		else if (errno != ENFILE && errno != EMFILE && errno != ENOMEM && errno != EINTR)
			not_a_request();
		return;
	}
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != request_owner || st.st_nlink != 1 || st.st_size < 1 ||
	    st.st_size > LINE_MAX_) {
		close(fd);
		not_a_request();
		return;
	}
	blocked = 0;
	seq++;
	n = read(fd, line, LINE_MAX_);
	close(fd);
	unlink(request_file);
	if (n <= 0 || line[n - 1] != '\n' || memchr(line, 0, n)) {
		memset(line, 0, sizeof(line));
		say("not a request line");
		goto out;
	}
	line[n] = 0;
	/* a word too many makes five, which nothing below accepts */
	fields = sscanf(line, "%7s %199s %199s %199s %1s", verb, a, b, c, more);
	memset(line, 0, sizeof(line));
	lower(a);
	lower(b);
	memcpy(old, nets, sizeof(old));
	old_count = count;
	strcpy(old_country, country);
	if (!strcmp(verb, "add") && (fields == 3 || fields == 4) && is_hex(a, 2, 2 * SSID_MAX) && is_hex(b, PSK_HEX, PSK_HEX) &&
	    (fields == 3 || (isupper((unsigned char)c[0]) && isupper((unsigned char)c[1]) && !c[2]))) {
		for (i = 0; i < count; i++)
			if (!strcmp(nets[i].ssid, a) && !strcmp(nets[i].psk, b))
				at = i;		/* the very same entry: only moved to the front */
		if (at < 0 && count >= NETWORKS_MAX) {
			say("%d networks are stored already: take one away first", NETWORKS_MAX);
			goto wipe;
		}
		if (at < 0)
			at = count++;
		/* to the front: the network stored last is preferred */
		memmove(&nets[1], &nets[0], at * sizeof(nets[0]));
		strcpy(nets[0].ssid, a);
		strcpy(nets[0].psk, b);
		if (fields == 4)
			strcpy(country, c);
		if (save() < 0) {
			memcpy(nets, old, sizeof(nets));
			count = old_count;
			strcpy(country, old_country);
			say("the network could not be stored");
			goto wipe;
		}
		say("stored");
		change = 1;
	} else if (!strcmp(verb, "remove") && fields == 2 && is_hex(a, 2, 2 * SSID_MAX)) {
		look();		/* which entry is in use, as of now */
		/* one entry of that name: not the one in use if there is a choice, else the older */
		for (i = 0; i < count; i++)
			if (!strcmp(nets[i].ssid, a) && (at < 0 || i != w_current))
				at = i;
		if (at < 0) {
			say("no such network is stored");
			goto wipe;
		}
		if ((at == w_current || count == 1) && !other_way_in()) {
			say(count == 1 ? "it is the only network stored and there is no cable: store another first" :
			    "the camera is connected through it and there is no cable: join another first");
			goto wipe;
		}
		memmove(&nets[at], &nets[at + 1], (count - at - 1) * sizeof(nets[0]));
		count--;
		memset(&nets[count], 0, sizeof(nets[0]));
		if (save() < 0) {
			memcpy(nets, old, sizeof(nets));
			count = old_count;
			say("the network could not be taken away");
			goto wipe;
		}
		say("removed");
		change = count > 0;
	} else {
		say("not a request this program knows");
	}
wipe:
	memset(old, 0, sizeof(old));
	memset(b, 0, sizeof(b));
out:
	write_status();
	if (change >= 0) {
		/* whoever asked over Wi-Fi reads the answer before the link moves */
		sleep(ANSWER_FIRST_S);
		apply(change);
	}
	if (look())
		write_status();
}

/* A directory of ours inside one of ours: made if missing, never followed. */
/* A reset by the button forgets the networks too: the script keyd runs after
 * a reset (native/restart-services.sh, root) leaves a file "forget-all" in
 * our directory. Everything goes, whatever the rules for "remove" say: the
 * person holding the button is at the camera, and a camera without a
 * network starts as a network of its own (set-up mode). */
static void forget_all_if_asked(void)
{
	char path[300];
	struct stat st;

	snprintf(path, sizeof(path), "%s/forget-all", wifi_dir);
	if (lstat(path, &st) < 0)
		return;
	unlink(path);
	if (!S_ISREG(st.st_mode) || st.st_uid != geteuid())
		return;
	seq++;
	memset(nets, 0, sizeof(nets));
	count = 0;
	country[0] = 0;
	if (save() < 0)
		say("the list could not be written without its networks");
	else
		say("reset: all networks forgotten");
	write_status();
	apply(0);
	if (look())
		write_status();
}

static int own_dir(const char *path, mode_t mode, uid_t owner, gid_t group)
{
	struct stat st;

	mkdir(path, mode);
	if (lstat(path, &st) < 0 || !S_ISDIR(st.st_mode))
		return -1;
	if (geteuid() == 0 && lchown(path, owner, group) < 0)
		return -1;
	return chmod(path, mode);
}

int main(int argc, char **argv)
{
	char path[300], *end;
	struct stat st;
	long id;
	int tick = 0;

	umask(022);
	if (argc != 7 && argc != 8) {
		fprintf(stderr, "usage: wifid <request file> <request owner's user id> <wifi dir> <status dir> <apply command> "
				"<wpa_cli program> [<wifi user id>]\n");
		return 1;
	}
	request_file = argv[1];
	id = strtol(argv[2], &end, 10);
	wifi_dir = argv[3];
	status_dir = argv[4];
	apply_command = argv[5];
	wpa_cli = argv[6];
	if (argc == 8)
		wifi_uid = atoi(argv[7]);
	if (id <= 0 || *end || strlen(wifi_dir) > 200 || strlen(status_dir) > 200 || strlen(apply_command) > 300 || wifi_uid <= 0) {
		fprintf(stderr, "wifid: the request owner must be a user other than root, and the paths must not be long\n");
		return 1;
	}
	request_owner = id;
	mkdir(status_dir, 0755);
	if (lstat(status_dir, &st) < 0 || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || chmod(status_dir, 0755) < 0) {
		fprintf(stderr, "wifid: %s is not a directory of ours\n", status_dir);
		return 1;
	}
	snprintf(path, sizeof(path), "%s/log", status_dir);
	unlink(path);
	if (!freopen(path, "a", stderr))	/* appended: watchd cuts a log that grows */
		return 1;
	setvbuf(stderr, NULL, _IOLBF, 0);
	/* our directory: root's, readable by the wifi user's group; in it the
	 * one place that is the wifi user's, for wpa_supplicant's socket */
	snprintf(path, sizeof(path), "%s/sockets", wifi_dir);
	if (own_dir(wifi_dir, 0750, geteuid(), wifi_uid) < 0 || lstat(wifi_dir, &st) < 0 || st.st_uid != geteuid() ||
	    own_dir(path, 0770, wifi_uid, wifi_uid) < 0) {
		fprintf(stderr, "wifid: %s cannot be made the directory for Wi-Fi\n", wifi_dir);
		return 1;
	}
	if (unlink(request_file) < 0 && errno != ENOENT)
		rmdir(request_file);
	{
		int loaded = load(), forgot = 0;

		/* A network given in set-up mode that could not be joined is
		 * forgotten again: the Wi-Fi script (native/wifi-init.sh) leaves a
		 * file "forget-newest" in our directory before it restarts the
		 * camera into set-up mode, and this is the start after that. The
		 * newest entry is the first. */
		snprintf(path, sizeof(path), "%s/forget-newest", wifi_dir);
		if (lstat(path, &st) == 0) {
			if (S_ISREG(st.st_mode) && st.st_uid == geteuid() && count > 0) {
				memmove(nets, nets + 1, (count - 1) * sizeof(nets[0]));
				memset(&nets[--count], 0, sizeof(nets[0]));
				forgot = 1;
				fprintf(stderr, "wifid: the network given in set-up mode could not be joined: forgotten again\n");
			}
			unlink(path);
		}
		/* our list is what counts: wpa_supplicant's file is made from it again */
		if ((loaded || forgot) && save() < 0)
			fprintf(stderr, "wifid: the files could not be written again from the list\n");
	}
	fprintf(stderr, "wifid: %d network(s) stored\n", count);
	look();
	write_status();
	for (;;) {
		forget_all_if_asked();
		handle();
		if (++tick >= LOOK_EVERY_S) {
			tick = 0;
			if (look())
				write_status();
		}
		sleep(1);
	}
}
