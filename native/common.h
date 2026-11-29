/*
 * common.h: what the camera's network services share (rtspserve, speakd).
 * One copy of the parts that decide who gets in:
 *
 *   - MD5 and the HTTP Digest check (RFC 2617, with and without qop). The
 *     password file holds one line "<user>:<32 hex digits>", the digits being
 *     MD5(user ":cloudcam:" password); the password itself is stored nowhere.
 *   - the rule that a client must be on one of the camera's own local
 *     networks (its address inside the subnet of the interface it came in on)
 *   - giving up root once the port is open and the password file is read
 *
 * Everything is static: include it once in each program.
 */
#ifndef BENCH_COMMON_H
#define BENCH_COMMON_H

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <ifaddrs.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define REALM "cloudcam"

static char cred_user[64], cred_ha1[33];
static int have_cred;
static const char *cred_path;

/* ---- MD5 (RFC 1321), one call, short inputs only ---- */

static const unsigned int md5_k[64] = {
	0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
	0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
	0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
	0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
	0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
	0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
	0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
	0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
};
static const unsigned char md5_s[64] = {
	7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
	5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
	4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
	6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
};

/* hex[33] = MD5 of the string, in lower-case hex. Longer than 900 bytes: empty. */
static void md5_hex(const char *text, char *hex)
{
	static unsigned char m[1024];
	size_t len = strlen(text), total, off;
	unsigned int h[4] = { 0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476 };
	unsigned long long bits = (unsigned long long)len * 8;
	int i;

	hex[0] = 0;
	if (len > 900)
		return;
	total = ((len + 8) / 64 + 1) * 64;
	memset(m, 0, total);
	memcpy(m, text, len);
	m[len] = 0x80;
	for (i = 0; i < 8; i++)
		m[total - 8 + i] = (unsigned char)(bits >> (8 * i));
	for (off = 0; off < total; off += 64) {
		unsigned int w[16], a = h[0], b = h[1], c = h[2], d = h[3];

		for (i = 0; i < 16; i++)
			w[i] = m[off + 4 * i] | (m[off + 4 * i + 1] << 8) |
			       (m[off + 4 * i + 2] << 16) | ((unsigned int)m[off + 4 * i + 3] << 24);
		for (i = 0; i < 64; i++) {
			unsigned int f, t;
			int g;

			if (i < 16) {
				f = (b & c) | (~b & d);
				g = i;
			} else if (i < 32) {
				f = (d & b) | (~d & c);
				g = (5 * i + 1) & 15;
			} else if (i < 48) {
				f = b ^ c ^ d;
				g = (3 * i + 5) & 15;
			} else {
				f = c ^ (b | ~d);
				g = (7 * i) & 15;
			}
			t = a + f + md5_k[i] + w[g];
			a = d;
			d = c;
			c = b;
			b += (t << md5_s[i]) | (t >> (32 - md5_s[i]));
		}
		h[0] += a;
		h[1] += b;
		h[2] += c;
		h[3] += d;
	}
	for (i = 0; i < 16; i++)
		sprintf(hex + 2 * i, "%02x", (h[i / 4] >> (8 * (i % 4))) & 0xff);
}

/* Stops the program if the MD5 above is not MD5 (a miscompile would let nobody in, or anybody). */
static void md5_self_test(const char *who)
{
	char hex[33];

	md5_hex("abc", hex);
	if (strcmp(hex, "900150983cd24fb0d6963f7d28e17f72")) {
		fprintf(stderr, "%s: MD5 self-test failed\n", who);
		exit(1);
	}
}

/* ---- small helpers ---- */

/* Milliseconds on the clock that only runs forward. "long long": a 32-bit
 * long, which is what this camera has, overflows after 24.86 days. */
static long long now_ms(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000LL + ts.tv_nsec / 1000000L;
}

/* The whole buffer within two seconds, however slowly the client takes it. */
static int send_all(int fd, const unsigned char *p, size_t n)
{
	long long deadline = now_ms() + 2000;

	while (n) {
		ssize_t r = send(fd, p, n, MSG_NOSIGNAL);

		if (r <= 0)
			return -1;	/* error, or the 1 s send time-out */
		p += r;
		n -= r;
		if (n && now_ms() > deadline)
			return -1;
	}
	return 0;
}

static void random_hex(char *hex, int bytes)
{
	unsigned char r[16];
	int fd = open("/dev/urandom", O_RDONLY), i;

	if (bytes > 16)
		bytes = 16;
	if (fd < 0 || read(fd, r, bytes) != bytes) {
		fprintf(stderr, "no random numbers\n");
		exit(1);
	}
	close(fd);
	for (i = 0; i < bytes; i++)
		sprintf(hex + 2 * i, "%02x", r[i]);
}

/* One line "<user>:<32 hex digits>"; anything else means nobody is served. */
static void load_credentials(void)
{
	char line[160], *colon;
	FILE *f = fopen(cred_path, "r");
	size_t i;

	have_cred = 0;
	if (!f)
		return;
	if (!fgets(line, sizeof(line), f)) {
		fclose(f);
		return;
	}
	fclose(f);
	line[strcspn(line, "\r\n")] = 0;
	colon = strrchr(line, ':');
	if (!colon || colon == line || strlen(colon + 1) != 32 || (size_t)(colon - line) >= sizeof(cred_user))
		return;
	for (i = 0; i < 32; i++) {
		if (!isxdigit((unsigned char)colon[1 + i]))
			return;
		cred_ha1[i] = tolower((unsigned char)colon[1 + i]);
	}
	cred_ha1[32] = 0;
	*colon = 0;
	if (strchr(line, '"') || strchr(line, ':'))
		return;
	strcpy(cred_user, line);
	have_cred = 1;
}

/* Is the peer inside the subnet of the local address this socket arrived on? */
static int peer_is_local(int fd)
{
	struct sockaddr_in local, peer;
	socklen_t len = sizeof(local);
	struct ifaddrs *list, *i;
	int ok = 0;

	if (getsockname(fd, (struct sockaddr *)&local, &len) < 0 || local.sin_family != AF_INET)
		return 0;
	len = sizeof(peer);
	if (getpeername(fd, (struct sockaddr *)&peer, &len) < 0 || peer.sin_family != AF_INET)
		return 0;
	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;
		struct sockaddr_in *m = (struct sockaddr_in *)i->ifa_netmask;

		if (!a || !m || a->sin_family != AF_INET)
			continue;
		if (a->sin_addr.s_addr != local.sin_addr.s_addr)
			continue;
		if (m->sin_addr.s_addr &&
		    (peer.sin_addr.s_addr & m->sin_addr.s_addr) ==
		    (local.sin_addr.s_addr & m->sin_addr.s_addr))
			ok = 1;
	}
	freeifaddrs(list);
	return ok;
}

/* Everything that needs root is done: from here on be this unprivileged
 * user, with only the groups given (3003 "inet" is what Amazon's kernel
 * wants for network sockets, 1005 "audio" for the sound devices). */
static void give_up_root(const char *who, int id, const gid_t *groups, int count)
{
	if (id <= 0)
		return;
	if (setgroups(count, groups) < 0 || setgid(id) < 0 || setuid(id) < 0 ||
	    getuid() != (uid_t)id || geteuid() != (uid_t)id || setuid(0) == 0) {
		fprintf(stderr, "%s: could not give up root\n", who);
		exit(1);
	}
}

/* ---- request headers and the Digest check ---- */

/* Value of a header in a request (NUL-terminated copy), or NULL. */
static const char *header(const char *req, const char *name, char *val, size_t valsz)
{
	size_t nl = strlen(name);
	const char *p = req;

	while ((p = strstr(p, "\r\n")) != NULL) {
		p += 2;
		if (!strncasecmp(p, name, nl) && p[nl] == ':') {
			const char *e;
			size_t n;

			p += nl + 1;
			while (*p == ' ' || *p == '\t')
				p++;
			e = strstr(p, "\r\n");
			n = e ? (size_t)(e - p) : strlen(p);
			if (n >= valsz)
				return NULL;
			memcpy(val, p, n);
			val[n] = 0;
			return val;
		}
	}
	return NULL;
}

/* name="value" or name=value out of an Authorization header. */
static int auth_param(const char *auth, const char *name, char *val, size_t valsz)
{
	size_t nl = strlen(name);
	const char *p = auth;

	while ((p = strstr(p, name)) != NULL) {
		if ((p == auth || p[-1] == ' ' || p[-1] == ',') && p[nl] == '=') {
			const char *e;
			size_t n;

			p += nl + 1;
			if (*p == '"') {
				p++;
				e = strchr(p, '"');
			} else {
				e = p + strcspn(p, ", ");
			}
			if (!e)
				return 0;
			n = e - p;
			if (n >= valsz)
				return 0;
			memcpy(val, p, n);
			val[n] = 0;
			return 1;
		}
		p += nl;
	}
	return 0;
}

static int same_text(const char *a, const char *b)
{
	unsigned char diff = 0;
	size_t i, n = strlen(a);

	if (n != strlen(b))
		return 0;
	for (i = 0; i < n; i++)
		diff |= (unsigned char)tolower((unsigned char)a[i]) ^ (unsigned char)tolower((unsigned char)b[i]);
	return diff == 0;
}

/* Is this Authorization header a right answer to the nonce we gave, for this
 * method? Works for the old form (no qop) and for qop=auth. */
static int digest_ok(const char *auth, const char *method, const char *nonce_given)
{
	char user[64], nonce[72], uri[300], response[40], qop[16], nc[16], cnonce[72];
	char a2[400], ha2[33], a3[300], want[33];

	if (!have_cred || !auth || strncasecmp(auth, "Digest ", 7))
		return 0;
	if (!auth_param(auth, "username", user, sizeof(user)) ||
	    !auth_param(auth, "nonce", nonce, sizeof(nonce)) ||
	    !auth_param(auth, "uri", uri, sizeof(uri)) ||
	    !auth_param(auth, "response", response, sizeof(response)))
		return 0;
	if (strcmp(user, cred_user) || strcmp(nonce, nonce_given))
		return 0;
	snprintf(a2, sizeof(a2), "%s:%s", method, uri);
	md5_hex(a2, ha2);
	if (auth_param(auth, "qop", qop, sizeof(qop))) {
		if (strcmp(qop, "auth") || !auth_param(auth, "nc", nc, sizeof(nc)) ||
		    !auth_param(auth, "cnonce", cnonce, sizeof(cnonce)))
			return 0;
		snprintf(a3, sizeof(a3), "%s:%s:%s:%s:auth:%s", cred_ha1, nonce_given, nc, cnonce, ha2);
	} else {
		snprintf(a3, sizeof(a3), "%s:%s:%s", cred_ha1, nonce_given, ha2);
	}
	md5_hex(a3, want);
	return want[0] && same_text(want, response);
}

#endif
