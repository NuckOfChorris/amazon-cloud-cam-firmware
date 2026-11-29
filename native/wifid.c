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
 * at all. A typing mistake in a new network cannot cut the camera off,
 * because the networks that worked are still there.
 *
 * The control service (native/speakd.c, not root) takes a request from
 * somebody with the camera's login, encrypted on the way (the name and key
 * of a network are nobody else's business), and puts it down as <request
 * file>, one line:
 *
 *   add <network name, hexadecimal> <WPA2 key, 64 hexadecimal digits> [<country, two letters>]
 *   remove <network name, hexadecimal>
 *
 * The key is the 256-bit key WPA2 uses (PBKDF2 of the password and the
 * name, worked out by whoever sends it): the password itself never reaches
 * the camera. This program, root, checks the line, rewrites <wifi
 * dir>/networks (its own list) and <wifi dir>/wpa.conf (for wpa_supplicant)
 * and runs "<apply command> on" (or "off" when the last network was taken
 * away), which starts Wi-Fi or has the running wpa_supplicant read the list
 * again (native/wifi-apply.sh). A network that is already stored is moved to
 * the front with its new key. A fifth network is refused: take one away
 * first.
 *
 * <status dir>/status, "key=value" lines, for the control service:
 *   seq      requests handled since the start
 *   result   what became of the last one: "stored", "removed", or why not
 *   count    networks stored; ssid0 .. ssid3 their names (hexadecimal),
 *            preferred first. Keys are never shown.
 *   country  the country code in use, if any
 *   state    off (no wlan0, or wpa_supplicant not answering), or what
 *            wpa_supplicant says: scanning, associating, completed, ...
 *   current  which stored network it is connected to (0 .. 3), or nothing
 *   address  the address on wlan0, signal the received strength in dBm
 *
 * Root: the Wi-Fi directory belongs to the system. Static, glibc.
 */
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define NETWORKS_MAX 4
#define SSID_MAX 32		/* bytes */
#define PSK_HEX 64
#define LINE_MAX_ 200
#define LOOK_EVERY_S 5		/* how often wpa_supplicant is asked how it is */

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
static char result[80] = "";
static char w_state[24] = "off", w_address[40] = "";
static int w_current = -1, w_signal, w_has_signal;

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

/* Writes a file beside its place and moves it there. 0 when that worked. */
static int put_file(const char *name, const char *text, mode_t mode, int for_wifi_user)
{
	char path[300], tmp[310];
	size_t len = strlen(text);
	int fd;

	snprintf(path, sizeof(path), "%s/%s", wifi_dir, name);
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	if (fd < 0)
		return -1;
	if (write(fd, text, len) != (ssize_t)len || fchmod(fd, mode) < 0 ||
	    (for_wifi_user && geteuid() == 0 && fchown(fd, wifi_uid, wifi_uid) < 0) || fsync(fd) < 0) {
		close(fd);
		unlink(tmp);
		return -1;
	}
	if (close(fd) < 0 || rename(tmp, path) < 0) {
		unlink(tmp);
		return -1;
	}
	return 0;
}

static void load(void)
{
	char path[300], line[LINE_MAX_], a[LINE_MAX_], b[LINE_MAX_];
	FILE *f;

	count = 0;
	country[0] = 0;
	snprintf(path, sizeof(path), "%s/networks", wifi_dir);
	f = fopen(path, "r");
	if (!f)
		return;
	while (fgets(line, sizeof(line), f)) {
		if (sscanf(line, "country %2s", a) == 1 && isupper((unsigned char)a[0]) && isupper((unsigned char)a[1])) {
			strcpy(country, a);
		} else if (count < NETWORKS_MAX && sscanf(line, "%s %s", a, b) == 2 && is_hex(a, 2, 2 * SSID_MAX) &&
			   is_hex(b, PSK_HEX, PSK_HEX)) {
			strcpy(nets[count].ssid, a);
			strcpy(nets[count].psk, b);
			count++;
		}
	}
	fclose(f);
}

/* Our list and wpa_supplicant's file, both from what is in memory. */
static int save(void)
{
	static char text[NETWORKS_MAX * 400 + 400];
	size_t n = 0;
	int i;

	if (country[0])
		n += snprintf(text + n, sizeof(text) - n, "country %s\n", country);
	for (i = 0; i < count; i++)
		n += snprintf(text + n, sizeof(text) - n, "%s %s\n", nets[i].ssid, nets[i].psk);
	if (put_file("networks", text, 0600, 0) < 0)
		return -1;
	if (!count) {
		char path[300];

		snprintf(path, sizeof(path), "%s/wpa.conf", wifi_dir);
		if (unlink(path) < 0 && errno != ENOENT)
			return -1;
		return 0;
	}
	n = snprintf(text, sizeof(text), "ctrl_interface=%s/sockets\nupdate_config=0\np2p_disabled=1\n", wifi_dir);
	if (country[0])
		n += snprintf(text + n, sizeof(text) - n, "country=%s\n", country);
	for (i = 0; i < count; i++)
		n += snprintf(text + n, sizeof(text) - n,
			      "network={\n\tssid=%s\n\tscan_ssid=1\n\tkey_mgmt=WPA-PSK\n\tpsk=%s\n\tpriority=%d\n}\n",
			      nets[i].ssid, nets[i].psk, NETWORKS_MAX - i);
	return put_file("wpa.conf", text, 0660, 1);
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

/* Runs a program and gives its output; -1 when it could not be run or said no. */
static int run(char *const argv[], char *out, size_t outsz)
{
	int fds[2], status;
	size_t got = 0;
	pid_t pid;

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
		execv(argv[0], argv);
		_exit(127);
	}
	close(fds[1]);
	for (;;) {
		char skip[256];
		ssize_t r = out && got + 1 < outsz ? read(fds[0], out + got, outsz - 1 - got) : read(fds[0], skip, sizeof(skip));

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
	if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0)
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
	char *status_argv[] = { (char *)wpa_cli, "-p", sockets, "-i", "wlan0", "status", NULL };
	char *signal_argv[] = { (char *)wpa_cli, "-p", sockets, "-i", "wlan0", "signal_poll", NULL };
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

static void handle(void)
{
	char line[LINE_MAX_ + 1], verb[8] = "", a[LINE_MAX_] = "", b[LINE_MAX_] = "", c[LINE_MAX_] = "", more[2] = "";
	struct network old[NETWORKS_MAX];
	struct stat st;
	char old_country[3];
	ssize_t n;
	int fd = open(request_file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK), i, at = -1, old_count, fields;

	if (fd < 0) {
		if (errno != ENOENT && errno != ENFILE && errno != EMFILE && errno != ENOMEM && errno != EINTR) {
			if (unlink(request_file) < 0)
				rmdir(request_file);
		}
		return;
	}
	seq++;
	if (fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_uid != request_owner || st.st_nlink != 1 || st.st_size < 1 ||
	    st.st_size > LINE_MAX_) {
		close(fd);
		if (unlink(request_file) < 0)
			rmdir(request_file);
		say("not a request from the control service");
		goto out;
	}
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
	for (i = 0; i < count; i++)
		if (!strcmp(nets[i].ssid, a))
			at = i;
	if (!strcmp(verb, "add") && (fields == 3 || fields == 4) && is_hex(a, 2, 2 * SSID_MAX) && is_hex(b, PSK_HEX, PSK_HEX) &&
	    (fields == 3 || (isupper((unsigned char)c[0]) && isupper((unsigned char)c[1]) && !c[2]))) {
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
		apply(1);
	} else if (!strcmp(verb, "remove") && fields == 2 && is_hex(a, 2, 2 * SSID_MAX)) {
		if (at < 0) {
			say("no such network is stored");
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
		apply(count > 0);
	} else {
		say("not a request this program knows");
	}
wipe:
	memset(old, 0, sizeof(old));
	memset(b, 0, sizeof(b));
out:
	look();
	write_status();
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
	if (!freopen(path, "w", stderr))
		return 1;
	setvbuf(stderr, NULL, _IOLBF, 0);
	mkdir(wifi_dir, 0770);
	if (unlink(request_file) < 0 && errno != ENOENT)
		rmdir(request_file);
	load();
	fprintf(stderr, "wifid: %d network(s) stored\n", count);
	look();
	write_status();
	for (;;) {
		handle();
		if (++tick >= LOOK_EVERY_S) {
			tick = 0;
			if (look())
				write_status();
		}
		sleep(1);
	}
}
