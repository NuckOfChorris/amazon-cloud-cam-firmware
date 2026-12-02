/*
 * setupd: the page a phone sees in set-up mode.
 *
 *   setupd <port> <user id> <page dir> <name> <wifi request file>
 *          <wifid's status file> <survey file> <reason file>
 *
 * In set-up mode (native/setup-init.sh) the camera is a Wi-Fi network of
 * its own, with no password, and whoever joins it is to tell the camera
 * which network to use from then on. This is the web server for that: port
 * 80 on the camera's own address, plain HTTP, nothing else.
 *
 *   GET  /            the page (<page dir>/index.html), and /nacl.js beside
 *                     it (TweetNaCl in JavaScript, public domain)
 *   GET  /state       {"name": this camera's name, "key": our public key for
 *                     POST /wifi, "seq" and "result" from wifid, "stored":
 *                     how many networks the camera knows, "max",
 *                     "reason": why the camera is in set-up mode (none,
 *                     asked, failed), "networks": what the radio hears,
 *                     strongest first: [{"ssid": hexadecimal, "signal": per
 *                     cent, "usable": can the camera join that kind}]}
 *   POST /wifi        a new network, sealed exactly as for the control
 *                     service's POST /wifi (native/speakd.c): three lines of
 *                     hexadecimal, the sender's public key, a nonce, and
 *                     the box of "add\n<seq>\n<name, hex>\n<WPA2 key, hex>".
 *                     202: handed to wifid (root), which stores it; ask
 *                     /state until seq changes.
 *   anything else,    302 to the page. Phones ask for a known address when
 *   or another host   they join a network, and an answer they did not expect
 *                     makes them open the page by themselves.
 *
 * Why sealed: the network has no password, so everything said on it can be
 * heard nearby. The page works the WPA2 key out from the password (the
 * password itself never leaves the phone) and seals it to the key in
 * /state. That keeps a listener out. It does not keep out somebody who puts
 * up a network of the same name and a page of their own: no set-up over an
 * open network can, and that is why set-up mode needs the button or an
 * empty camera, and ends by itself.
 *
 * No login: a camera in set-up mode has none that the person in front of it
 * knows. What can be done here is one thing, adding a network, and wifid
 * never takes one away for it.
 *
 * Binds its port as root, then is user <user id> for good (the same user
 * as the control service: the request file is checked by wifid for that
 * owner). Static, glibc.
 */
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <ifaddrs.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "common.h"
#include "third-party/tweetnacl/tweetnacl.h"

#define REQUEST_MAX 4096
#define WIFI_PLAIN_MAX 176	/* as in native/speakd.c */
#define NETWORKS_MAX 4
#define SURVEY_MAX 30
#define FILE_MAX (96 * 1024)

static const char *page_dir, *unit_name, *wifi_request, *wifi_status, *survey_file, *reason_file;
static unsigned char box_pk[32], box_sk[32];
static int children;

void randombytes(unsigned char *out, unsigned long long n)
{
	int fd = open("/dev/urandom", O_RDONLY);
	unsigned long long got = 0;

	while (fd >= 0 && got < n) {
		ssize_t k = read(fd, out + got, n - got);

		if (k <= 0)
			break;
		got += k;
	}
	if (fd >= 0)
		close(fd);
	if (got < n) {
		fprintf(stderr, "setupd: no random numbers\n");
		exit(1);
	}
}

static void respond(int fd, const char *status, const char *type, const char *extra, const char *body, size_t len)
{
	char head[512];
	int n = snprintf(head, sizeof(head),
			 "HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %lu\r\nCache-Control: no-store\r\n"
			 "Connection: close\r\n%s\r\n", status, type, (unsigned long)len, extra);

	if (send_all(fd, (const unsigned char *)head, n) == 0 && len)
		send_all(fd, (const unsigned char *)body, len);
}

static void respond_json(int fd, const char *status, const char *fmt, ...)
{
	static char body[8192];
	va_list ap;
	int n;

	va_start(ap, fmt);
	n = vsnprintf(body, sizeof(body), fmt, ap);
	va_end(ap);
	if (n < 0 || n >= (int)sizeof(body))
		n = 0;
	respond(fd, status, "application/json", "", body, n);
}

/* A whole small file, or -1. Never follows a link. */
static long read_file(const char *path, char *buf, size_t size)
{
	int fd = open(path, O_RDONLY | O_NOFOLLOW);
	long got = 0;

	if (fd < 0)
		return -1;
	for (;;) {
		ssize_t n = read(fd, buf + got, size - 1 - got);

		if (n < 0) {
			close(fd);
			return -1;
		}
		if (n == 0)
			break;
		got += n;
		if ((size_t)got >= size - 1)
			break;
	}
	close(fd);
	buf[got] = 0;
	return got;
}

static int unhex(const char *s, size_t digits, unsigned char *out, size_t n)
{
	size_t i;

	if (digits != 2 * n)
		return -1;
	for (i = 0; i < n; i++) {
		int hi = (unsigned char)s[2 * i], lo = (unsigned char)s[2 * i + 1];

		if (!isxdigit(hi) || !isxdigit(lo))
			return -1;
		hi = isdigit(hi) ? hi - '0' : tolower(hi) - 'a' + 10;
		lo = isdigit(lo) ? lo - '0' : tolower(lo) - 'a' + 10;
		out[i] = hi << 4 | lo;
	}
	return 0;
}

/* One value of "key=value" lines; only letters, digits and plain
 * punctuation come out (it goes into a JSON string). */
static void text_value(const char *text, const char *key, char *out, size_t outsz)
{
	size_t klen = strlen(key), i, n;
	const char *p = text;

	out[0] = 0;
	while (*p) {
		const char *eol = strchr(p, '\n');

		n = eol ? (size_t)(eol - p) : strlen(p);
		if (n > klen && !strncmp(p, key, klen) && p[klen] == '=') {
			n -= klen + 1;
			if (n >= outsz)
				n = outsz - 1;
			memcpy(out, p + klen + 1, n);
			out[n] = 0;
		}
		if (!eol)
			break;
		p = eol + 1;
	}
	for (i = 0; out[i]; i++)
		if (out[i] == '"' || out[i] == '\\' || (unsigned char)out[i] < 0x20 || (unsigned char)out[i] > 0x7e)
			out[i] = ' ';
}

/* ---- what the radio hears ---- */

struct heard {
	char ssid[33];
	int len, signal, usable;
};

/* The driver's table (iwpriv ra0 get_site_survey), fixed columns: channel 4,
 * name 33, address 20, security 23, signal 9. A name that the driver could
 * not print is given as "0x..." and cut short: left out. */
static int read_survey(struct heard *list, int max)
{
	static char text[16384];
	char *line, *next;
	int count = 0, i;

	if (read_file(survey_file, text, sizeof(text)) < 0)
		return 0;
	for (line = text; line && *line; line = next) {
		char *eol = strchr(line, '\n');
		char ssid[34], security[24];
		int len, signal, usable;

		next = eol ? eol + 1 : NULL;
		if (eol)
			*eol = 0;
		if (strlen(line) < 89 || !isdigit((unsigned char)line[0]) || line[39] != ':' || line[42] != ':')
			continue;
		memcpy(ssid, line + 4, 33);
		ssid[33] = 0;
		for (len = 33; len > 0 && ssid[len - 1] == ' '; len--)
			;
		ssid[len] = 0;
		if (len == 0 || len > 32 || !strncmp(ssid, "0x", 2))
			continue;
		memcpy(security, line + 57, 23);
		security[23] = 0;
		signal = atoi(line + 80);
		if (signal < 0)
			signal = 0;
		if (signal > 100)
			signal = 100;
		/* wifid stores a WPA2 key: a network with a pre-shared key */
		usable = strstr(security, "PSK") != NULL;
		for (i = 0; i < count; i++)
			if (list[i].len == len && !memcmp(list[i].ssid, ssid, len))
				break;
		if (i < count) {
			if (signal > list[i].signal) {
				list[i].signal = signal;
				list[i].usable = usable;
			}
			continue;
		}
		if (count == max)
			continue;
		memcpy(list[count].ssid, ssid, len + 1);
		list[count].len = len;
		list[count].signal = signal;
		list[count].usable = usable;
		count++;
	}
	/* strongest first */
	for (i = 1; i < count; i++) {
		struct heard h = list[i];
		int k = i;

		while (k > 0 && list[k - 1].signal < h.signal) {
			list[k] = list[k - 1];
			k--;
		}
		list[k] = h;
	}
	return count;
}

static int status_seq(char *text, size_t size)
{
	char v[16];

	if (read_file(wifi_status, text, size) < 0) {
		text[0] = 0;
		return -1;
	}
	text_value(text, "seq", v, sizeof(v));
	return atoi(v);
}

static void state_report(int fd)
{
	static char body[8192], status[1024];
	struct heard list[SURVEY_MAX];
	char result[90], v[16], reason[16] = "none", key[65];
	int count = read_survey(list, SURVEY_MAX), i, k, seq = status_seq(status, sizeof(status));
	size_t at;

	text_value(status, "result", result, sizeof(result));
	text_value(status, "count", v, sizeof(v));
	if (read_file(reason_file, reason, sizeof(reason)) > 0) {
		reason[strcspn(reason, "\r\n")] = 0;
		if (strcmp(reason, "asked") && strcmp(reason, "failed"))
			strcpy(reason, "none");
	} else {
		strcpy(reason, "none");
	}
	for (i = 0; i < 32; i++)
		snprintf(key + 2 * i, 3, "%02x", box_pk[i]);
	at = snprintf(body, sizeof(body),
		      "{\"name\": \"%s\", \"key\": \"%s\", \"seq\": %d, \"result\": \"%s\", \"stored\": %d, \"max\": %d, "
		      "\"reason\": \"%s\", \"networks\": [", unit_name, key, seq, result, atoi(v), NETWORKS_MAX, reason);
	for (i = 0; i < count && at < sizeof(body) - 200; i++) {
		at += snprintf(body + at, sizeof(body) - at, "%s{\"ssid\": \"", i ? ", " : "");
		for (k = 0; k < list[i].len; k++)
			at += snprintf(body + at, sizeof(body) - at, "%02x", (unsigned char)list[i].ssid[k]);
		at += snprintf(body + at, sizeof(body) - at, "\", \"signal\": %d, \"usable\": %s}", list[i].signal,
			       list[i].usable ? "true" : "false");
	}
	at += snprintf(body + at, sizeof(body) - at, "]}\n");
	respond(fd, "200 OK", "application/json", "", body, at);
}

/* POST /wifi: opens the sealed request and hands it to wifid as one line.
 * The same as take_wifi() in native/speakd.c, except that only "add" is
 * let through. Returns the status line; *why is the error text, or NULL. */
static const char *take_wifi(char *body, int seq_now, const char **why)
{
	static const char *shape = "add, the number from /state, a name in hexadecimal, a key in hexadecimal";
	unsigned char their_pk[32], nonce[24];
	static unsigned char c[16 + 16 + WIFI_PLAIN_MAX + 16], m[sizeof(c)];
	char tmp[260], *line[3], *text, *first, *second, number[12];
	size_t len[3], clen, mlen, i, digits;
	int k, fd, ok;

	for (k = 0; k < 3; k++) {
		size_t raw;

		line[k] = body;
		raw = strcspn(body, "\n");
		if (k < 2 && body[raw] != '\n') {
			*why = "three lines of hexadecimal";
			return "400 Bad Request";
		}
		len[k] = raw && body[raw - 1] == '\r' ? raw - 1 : raw;
		body += raw + (k < 2);
	}
	clen = len[2] / 2;
	if (unhex(line[0], len[0], their_pk, 32) < 0 || unhex(line[1], len[1], nonce, 24) < 0 || clen < 16 + 8 ||
	    clen > 16 + WIFI_PLAIN_MAX || unhex(line[2], len[2], c + 16, clen) < 0) {
		*why = "three lines of hexadecimal";
		return "400 Bad Request";
	}
	memset(c, 0, 16);
	if (crypto_box_open(m, c, 16 + clen, nonce, their_pk, box_sk) != 0) {
		*why = "could not read the request (load the page again)";
		return "400 Bad Request";
	}
	mlen = clen - 16;
	text = (char *)m + 32;
	for (i = 0; i < mlen; i++) {
		if (text[i] == '\n')
			text[i] = ' ';
		else if (!isalnum((unsigned char)text[i])) {
			memset(m, 0, sizeof(m));
			*why = shape;
			return "400 Bad Request";
		}
	}
	text[mlen] = '\n';
	first = memchr(text, ' ', mlen);
	second = first ? memchr(first + 1, ' ', mlen - (first + 1 - text)) : NULL;
	digits = second ? (size_t)(second - first - 1) : 0;
	if (!second || digits < 1 || digits > 9 || first - text != 3 || memcmp(text, "add", 3)) {
		memset(m, 0, sizeof(m));
		*why = shape;
		return "400 Bad Request";
	}
	for (i = 0; i < digits; i++)
		if (!isdigit((unsigned char)first[1 + i]))
			digits = 0;
	memcpy(number, first + 1, digits);
	number[digits] = 0;
	if (!digits || atoi(number) != seq_now) {
		memset(m, 0, sizeof(m));
		*why = "the camera's list of networks has changed since: try again";
		return "409 Conflict";
	}
	memmove(first, second, mlen + 1 - (second - text));
	mlen -= second - first;
	snprintf(tmp, sizeof(tmp), "%s.new", wifi_request);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	ok = fd >= 0 && write(fd, text, mlen + 1) == (ssize_t)(mlen + 1);
	if (fd >= 0 && close(fd) < 0)
		ok = 0;
	ok = ok && rename(tmp, wifi_request) == 0;
	memset(m, 0, sizeof(m));
	if (!ok) {
		unlink(tmp);
		*why = "could not hand the request on";
		return "500 Internal Server Error";
	}
	*why = NULL;
	return "202 Accepted";
}

static void send_page_file(int fd, const char *name, const char *type)
{
	static char buf[FILE_MAX];
	char path[300];
	long n;

	snprintf(path, sizeof(path), "%s/%s", page_dir, name);
	n = read_file(path, buf, sizeof(buf));
	if (n < 0)
		respond_json(fd, "500 Internal Server Error", "{\"error\": \"the page is missing from this image\"}\n");
	else
		respond(fd, "200 OK", type, "", buf, n);
}

/* Our own address as the client reached it: where to send a phone that
 * asked for something else. */
static void own_address(int fd, char *out, size_t size)
{
	struct sockaddr_in a;
	socklen_t len = sizeof(a);

	if (getsockname(fd, (struct sockaddr *)&a, &len) < 0 || !inet_ntop(AF_INET, &a.sin_addr, out, size))
		snprintf(out, size, "192.168.4.1");
}

static void serve(int fd)
{
	static char req[REQUEST_MAX + 1];
	char method[8], path[128], host[80], own[32], extra[96], v[32];
	struct timeval limit = { 4, 0 };
	size_t got = 0, head_len = 0, body_len = 0;
	const char *h;
	char *body;

	setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit));
	while (got < REQUEST_MAX) {
		ssize_t n = recv(fd, req + got, REQUEST_MAX - got, 0);
		char *end;

		if (n <= 0)
			return;
		got += n;
		req[got] = 0;
		end = strstr(req, "\r\n\r\n");
		if (!end)
			continue;
		head_len = end + 4 - req;
		h = header(req, "Content-Length", v, sizeof(v));
		body_len = h ? (size_t)atoi(h) : 0;
		if (body_len > REQUEST_MAX - head_len)
			return;
		if (got >= head_len + body_len)
			break;
	}
	if (!head_len || sscanf(req, "%7s %127s", method, path) != 2)
		return;
	body = req + head_len;
	body[body_len] = 0;
	own_address(fd, own, sizeof(own));
	h = header(req, "Host", host, sizeof(host));
	if (h) {
		char *colon = strchr(host, ':');

		if (colon)
			*colon = 0;
	}
	if (path[0] == '/' && strchr(path, '?'))
		*strchr(path, '?') = 0;

	/* a phone testing for the internet, or anything else not meant for us */
	if (!h || strcmp(host, own)) {
		snprintf(extra, sizeof(extra), "Location: http://%s/\r\n", own);
		respond(fd, "302 Found", "text/plain", extra, "", 0);
		return;
	}
	if (!strcmp(method, "GET") && (!strcmp(path, "/") || !strcmp(path, "/index.html"))) {
		send_page_file(fd, "index.html", "text/html; charset=utf-8");
	} else if (!strcmp(method, "GET") && !strcmp(path, "/nacl.js")) {
		send_page_file(fd, "nacl.js", "application/javascript");
	} else if (!strcmp(method, "GET") && !strcmp(path, "/state")) {
		state_report(fd);
	} else if (!strcmp(method, "POST") && !strcmp(path, "/wifi")) {
		static char status[1024];
		const char *why, *answer = take_wifi(body, status_seq(status, sizeof(status)), &why);

		if (why)
			respond_json(fd, answer, "{\"error\": \"%s\"}\n", why);
		else
			respond_json(fd, answer, "{\"wifi\": \"received\"}\n");
		fprintf(stderr, "setupd: a network was sent: %s\n", why ? why : "handed to wifid");
	} else {
		snprintf(extra, sizeof(extra), "Location: http://%s/\r\n", own);
		respond(fd, "302 Found", "text/plain", extra, "", 0);
	}
}

int main(int argc, char **argv)
{
	static const gid_t groups[] = { 3003 };	/* inet */
	struct sockaddr_in a;
	int lfd, one = 1, port, i;

	if (argc != 9) {
		fprintf(stderr, "usage: setupd <port> <user id> <page dir> <name> <wifi request file> "
				"<wifid's status file> <survey file> <reason file>\n");
		return 2;
	}
	port = atoi(argv[1]);
	page_dir = argv[3];
	unit_name = argv[4];
	wifi_request = argv[5];
	wifi_status = argv[6];
	survey_file = argv[7];
	reason_file = argv[8];
	if (strlen(unit_name) > 40 || strlen(page_dir) > 200 || strlen(wifi_request) > 200) {
		fprintf(stderr, "setupd: an argument is too long\n");
		return 2;
	}
	for (i = 0; unit_name[i]; i++)
		if (!isalnum((unsigned char)unit_name[i]) && unit_name[i] != '-') {
			fprintf(stderr, "setupd: the name may hold letters, digits and hyphens\n");
			return 2;
		}
	crypto_box_keypair(box_pk, box_sk);
	signal(SIGPIPE, SIG_IGN);
	lfd = socket(AF_INET, SOCK_STREAM, 0);
	setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(port);
	if (bind(lfd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(lfd, 8) < 0) {
		perror("setupd: listen");
		return 1;
	}
	give_up_root("setupd", atoi(argv[2]), groups, 1);
	fprintf(stderr, "setupd: the set-up page is on port %d, as user %d\n", port, (int)getuid());
	/* One process for each connection: a phone opens connections ahead of
	 * need and says nothing on them for seconds, and nobody else is to wait
	 * for that. At most sixteen at a time; beyond that they wait their turn. */
	for (;;) {
		int fd, status;
		pid_t pid;

		while (children > 0 && waitpid(-1, &status, WNOHANG) > 0)
			children--;
		fd = accept(lfd, NULL, NULL);
		if (fd < 0)
			continue;
		pid = children < 16 ? fork() : -1;
		if (pid == 0) {
			close(lfd);
			if (peer_is_local(fd))
				serve(fd);
			close(fd);
			_exit(0);
		}
		if (pid > 0)
			children++;
		else if (peer_is_local(fd))
			serve(fd);
		close(fd);
	}
}
