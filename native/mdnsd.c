/*
 * mdnsd: lets the home network find this camera without anybody knowing its
 * address. It answers multicast DNS (RFC 6762) for the unit's own name and
 * announces one service (DNS-SD, RFC 6763):
 *
 *   mdnsd <user id> <info file> <control port> <stream port> [<unclaimed flag file>]
 *
 *   <name>.local                          A    the address on that network
 *   _cloudcam._tcp.local                  PTR  <name>._cloudcam._tcp.local
 *   <name>._cloudcam._tcp.local           SRV  <control port> <name>.local
 *                                         TXT  id=<twelve digits> model=PB04JL
 *                                              fw=<image> rtsp=<stream port> api=<level>
 *                                              claimed=<1|0>: 0 while the camera has
 *                                              no login and waits to be given one
 *                                              (the flag file exists; native/keyd.c)
 *   _services._dns-sd._udp.local          PTR  _cloudcam._tcp.local
 *
 * Home Assistant's integration looks for _cloudcam._tcp and reads the TXT
 * entries; anything else on the network can use <name>.local.
 *
 * The info file (written by the Ethernet start-up script) holds the lines
 * id=, name= and firmware=; mdnsd waits for it. Nothing in the answers is
 * secret: the name and the id are derived from the unit's hardware address,
 * which every device on the network sees anyway. No login is involved.
 *
 * What it does and does not do:
 *   - every 3 s it looks at the network interfaces; it uses each one that is
 *     up, has a link, and has an IPv4 address other than a link-local one (169.254.x.x: the
 *     bench address is the same on every unit and no use to anybody else),
 *     joins the multicast group there, and announces three times a second
 *     apart when an address appears or changes
 *   - it answers questions from that network only, to the multicast group,
 *     or straight back to an asker that is not itself a multicast DNS
 *     program (source port other than 5353), and at most ten answers a second
 *   - on SIGTERM it says goodbye (answers with a lifetime of 0)
 *   - it does not probe for a name conflict before announcing (the name holds
 *     six digits of the unit's own address), does not answer for IPv6, and
 *     does not leave answers out because the asker already knows them
 *
 * How it is kept safe: it opens its port as root and then becomes the given
 * unprivileged user (group "inet") before it reads anything; every packet is
 * parsed with bounds checks and thrown away if anything is off; it never
 * sends more than one small packet per question.
 *
 * Static, glibc. Build: native/build.sh.
 */
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <grp.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "api-level.h"

#define MDNS_PORT 5353
#define MDNS_GROUP "224.0.0.251"
#define MAXIF 4
#define PKTMAX 1400		/* the most we send */
#define RXMAX 9000		/* the most we take in: a question packet may fill a large frame */
#define NAMEMAX 256
#define TTL_SHARED 4500		/* PTR, TXT */
#define TTL_HOST 120		/* SRV, A */
#define TTL_LEGACY 10
#define ANSWERS_PER_SECOND 10

#define T_A 1
#define T_PTR 12
#define T_TXT 16
#define T_SRV 33
#define T_ANY 255

#define W_META 1		/* PTR _services._dns-sd._udp.local */
#define W_TYPE 2		/* PTR _cloudcam._tcp.local */
#define W_SRV 4
#define W_TXT 8
#define W_A 16
#define W_ALL (W_META | W_TYPE | W_SRV | W_TXT | W_A)

struct lif {
	unsigned int index;
	in_addr_t addr, mask;
	char name[IFNAMSIZ];
};

static struct lif ifs[MAXIF];
static int nifs;
static int sock = -1;
static volatile sig_atomic_t leaving;

static char unit_name[48], unit_id[16], unit_fw[32];
static int control_port, stream_port;
static const char *unclaimed_file = "/tmp/keyd/unclaimed";

/* our four names, as text for comparing and in wire form for answering */
static char s_meta[] = "_services._dns-sd._udp.local", s_type[] = "_cloudcam._tcp.local";
static char s_inst[NAMEMAX], s_host[NAMEMAX];
static unsigned char w_meta[NAMEMAX], w_type[NAMEMAX], w_inst[NAMEMAX], w_host[NAMEMAX];
static int l_meta, l_type, l_inst, l_host;

/* Milliseconds on the clock that only runs forward. "long long": a 32-bit
 * long, which is what this camera has, overflows after 24.86 days. */
static long long now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

static void on_term(int sig)
{
	(void)sig;
	leaving = 1;
}

/* "a.b.c" into length-prefixed labels; the length written, or -1. */
static int wire_name(unsigned char *out, int outsz, const char *text)
{
	int n = 0;

	while (*text) {
		const char *dot = strchr(text, '.');
		int len = dot ? (int)(dot - text) : (int)strlen(text);

		if (len < 1 || len > 63 || n + len + 2 > outsz)
			return -1;
		out[n++] = len;
		memcpy(out + n, text, len);
		n += len;
		text += len + (dot ? 1 : 0);
	}
	out[n++] = 0;
	return n;
}

/* The name at *off of a received packet as lower-case dotted text; *off is
 * moved past it. Follows compression pointers, a limited number of them. */
static int read_name(const unsigned char *p, int len, int *off, char *out, int outsz)
{
	int o = *off, jumped = 0, hops = 0, n = 0, i;

	for (;;) {
		unsigned int c;

		if (o < 0 || o >= len)
			return -1;
		c = p[o];
		if (c == 0) {
			o++;
			break;
		}
		if ((c & 0xc0) == 0xc0) {
			int target;

			if (o + 1 >= len)
				return -1;
			target = (int)((c & 0x3f) << 8) | p[o + 1];
			if (!jumped)
				*off = o + 2;
			jumped = 1;
			if (++hops > 16 || target >= len)
				return -1;
			o = target;
			continue;
		}
		if (c & 0xc0)
			return -1;
		if (o + 1 + (int)c > len || n + (int)c + 2 > outsz)
			return -1;
		if (n)
			out[n++] = '.';
		for (i = 0; i < (int)c; i++)
			out[n++] = tolower(p[o + 1 + i]);
		o += 1 + (int)c;
	}
	out[n] = 0;
	if (!jumped)
		*off = o;
	return 0;
}

/* One record appended at o; the new end, or -1 when it does not fit. */
static int put_rr(unsigned char *b, int o, const unsigned char *name, int nlen, int type, int flush,
		  unsigned int ttl, const unsigned char *rdata, int rdlen)
{
	if (o < 0 || o + nlen + 10 + rdlen > PKTMAX)
		return -1;
	memcpy(b + o, name, nlen);
	o += nlen;
	b[o++] = type >> 8;
	b[o++] = type;
	b[o++] = flush ? 0x80 : 0;
	b[o++] = 1;			/* class IN */
	b[o++] = ttl >> 24;
	b[o++] = ttl >> 16;
	b[o++] = ttl >> 8;
	b[o++] = ttl;
	b[o++] = rdlen >> 8;
	b[o++] = rdlen;
	memcpy(b + o, rdata, rdlen);
	return o + rdlen;
}

/* The records named in "answers" and "extra" into a response that starts at
 * b + o (header already there); counts go into the header. dead: lifetime 0.
 * legacy: short lifetimes and no "this replaces what you have" mark. */
static int put_records(unsigned char *b, int o, int answers, int extra, in_addr_t addr, int dead, int legacy)
{
	unsigned char rd[NAMEMAX + 8], txt[200];
	int pass, count[2] = { 0, 0 }, n;

	for (pass = 0; pass < 2; pass++) {
		int w = pass ? extra & ~answers : answers;
		int flush = !legacy;
		unsigned int shared = dead ? 0 : legacy ? TTL_LEGACY : TTL_SHARED;
		unsigned int host = dead ? 0 : legacy ? TTL_LEGACY : TTL_HOST;

		if (w & W_META) {
			o = put_rr(b, o, w_meta, l_meta, T_PTR, 0, shared, w_type, l_type);
			count[pass]++;
		}
		if (w & W_TYPE) {
			o = put_rr(b, o, w_type, l_type, T_PTR, 0, shared, w_inst, l_inst);
			count[pass]++;
		}
		if (w & W_SRV) {
			rd[0] = rd[1] = rd[2] = rd[3] = 0;	/* priority, weight */
			rd[4] = control_port >> 8;
			rd[5] = control_port;
			memcpy(rd + 6, w_host, l_host);
			o = put_rr(b, o, w_inst, l_inst, T_SRV, flush, host, rd, 6 + l_host);
			count[pass]++;
		}
		if (w & W_TXT) {
			char item[64];
			int t = 0, k;
			const char *fmt[6] = { "id=%s", "model=%s", "fw=%s", "rtsp=%s", "api=%s", "claimed=%s" };
			char port[8];
			const char *val[6] = { unit_id, "PB04JL", unit_fw, port, CONTROL_API_TEXT,
					       access(unclaimed_file, F_OK) == 0 ? "0" : "1" };

			snprintf(port, sizeof(port), "%d", stream_port);
			for (k = 0; k < 6; k++) {
				n = snprintf(item, sizeof(item), fmt[k], val[k]);
				if (n < 1 || n >= (int)sizeof(item) || t + n + 1 > (int)sizeof(txt))
					continue;
				txt[t++] = n;
				memcpy(txt + t, item, n);
				t += n;
			}
			o = put_rr(b, o, w_inst, l_inst, T_TXT, flush, shared, txt, t);
			count[pass]++;
		}
		if (w & W_A) {
			memcpy(rd, &addr, 4);
			o = put_rr(b, o, w_host, l_host, T_A, flush, host, rd, 4);
			count[pass]++;
		}
		if (o < 0)
			return -1;
	}
	b[6] = 0;
	b[7] = count[0];
	b[10] = 0;
	b[11] = count[1];
	return o;
}

static void send_on(const struct lif *l, const unsigned char *b, int n, const struct sockaddr_in *to)
{
	struct ip_mreqn m;

	memset(&m, 0, sizeof(m));
	m.imr_ifindex = l->index;
	/* The address to send FROM. Without it the kernel takes the interface's first
	 * address, which on the cable is the fixed link-local one: the packet then names
	 * the routed address and comes from 169.254.x.x, and a listener may refuse a
	 * sender that is not in its own subnet. */
	m.imr_address.s_addr = l->addr;
	setsockopt(sock, IPPROTO_IP, IP_MULTICAST_IF, &m, sizeof(m));
	sendto(sock, b, n, 0, (const struct sockaddr *)to, sizeof(*to));
}

/* To one host, from this interface's own address. The kernel picks the way
 * out by the destination alone, and with a cable and Wi-Fi in one subnet that
 * is the cable even when it is unplugged; saying where the packet comes from
 * is what makes it leave by the interface it belongs to. */
static void send_from(const struct lif *l, const unsigned char *b, int n, const struct sockaddr_in *to)
{
	char control[CMSG_SPACE(sizeof(struct in_pktinfo))];
	struct iovec iov = { (void *)b, (size_t)n };
	struct msghdr m;
	struct cmsghdr *c;
	struct in_pktinfo info;

	memset(&m, 0, sizeof(m));
	memset(control, 0, sizeof(control));
	memset(&info, 0, sizeof(info));
	info.ipi_ifindex = l->index;
	info.ipi_spec_dst.s_addr = l->addr;
	m.msg_name = (void *)to;
	m.msg_namelen = sizeof(*to);
	m.msg_iov = &iov;
	m.msg_iovlen = 1;
	m.msg_control = control;
	m.msg_controllen = sizeof(control);
	c = CMSG_FIRSTHDR(&m);
	c->cmsg_level = IPPROTO_IP;
	c->cmsg_type = IP_PKTINFO;
	c->cmsg_len = CMSG_LEN(sizeof(info));
	memcpy(CMSG_DATA(c), &info, sizeof(info));
	sendmsg(sock, &m, 0);
}

/* Everything we have, to the group, on every interface in use. */
static void announce(int dead)
{
	unsigned char b[PKTMAX];
	struct sockaddr_in to;
	int i, n;

	memset(&to, 0, sizeof(to));
	to.sin_family = AF_INET;
	to.sin_port = htons(MDNS_PORT);
	to.sin_addr.s_addr = inet_addr(MDNS_GROUP);
	for (i = 0; i < nifs; i++) {
		memset(b, 0, 12);
		b[2] = 0x84;		/* a response, authoritative */
		n = put_records(b, 12, W_ALL, 0, ifs[i].addr, dead, 0);
		if (n > 0)
			send_on(&ifs[i], b, n, &to);
	}
}

/* The interfaces to use now; 1 when the set or an address has changed. */
static int look_at_interfaces(void)
{
	struct lif found[MAXIF];
	struct ifaddrs *list, *i;
	int n = 0, k, changed;

	memset(found, 0, sizeof(found));
	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i && n < MAXIF; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;
		struct sockaddr_in *m = (struct sockaddr_in *)i->ifa_netmask;
		in_addr_t host;

		if (!a || !m || a->sin_family != AF_INET || !i->ifa_name)
			continue;
		if (!(i->ifa_flags & IFF_UP) || !(i->ifa_flags & IFF_RUNNING) || (i->ifa_flags & IFF_LOOPBACK) ||
		    !(i->ifa_flags & IFF_MULTICAST))
			continue;		/* down, no link, or not a network */
		host = ntohl(a->sin_addr.s_addr);
		if ((host >> 16) == 0xa9fe || !m->sin_addr.s_addr)	/* 169.254.x.x, or no netmask */
			continue;
		for (k = 0; k < n; k++)
			if (!strncmp(found[k].name, i->ifa_name, IFNAMSIZ))
				break;
		if (k < n)
			continue;		/* one address per interface: the first */
		found[n].index = if_nametoindex(i->ifa_name);
		if (!found[n].index)
			continue;
		found[n].addr = a->sin_addr.s_addr;
		found[n].mask = m->sin_addr.s_addr;
		snprintf(found[n].name, sizeof(found[n].name), "%s", i->ifa_name);
		n++;
	}
	freeifaddrs(list);
	changed = n != nifs || memcmp(found, ifs, sizeof(found));
	for (k = 0; k < n; k++) {
		struct ip_mreqn m;

		/* asked for again each time: the kernel forgets it when an interface goes down */
		memset(&m, 0, sizeof(m));
		m.imr_multiaddr.s_addr = inet_addr(MDNS_GROUP);
		m.imr_ifindex = found[k].index;
		if (setsockopt(sock, IPPROTO_IP, IP_ADD_MEMBERSHIP, &m, sizeof(m)) < 0 && errno != EADDRINUSE)
			fprintf(stderr, "mdnsd: could not join the group on %s (%s)\n", found[k].name, strerror(errno));
	}
	if (changed) {
		memcpy(ifs, found, sizeof(ifs));
		nifs = n;
		fprintf(stderr, "mdnsd: %d interface%s in use%s%s%s%s\n", n, n == 1 ? "" : "s", n ? ":" : "",
			n > 0 ? " " : "", n > 0 ? ifs[0].name : "", n > 1 ? " and more" : "");
	}
	return changed;
}

/* Is the sender in this interface's network? With the cable and Wi-Fi both
 * in use that holds for two interfaces at once, and the question cannot say
 * which of them it came in by: each of them answers, with its own address. */
static int on_network_of(const struct lif *l, in_addr_t from)
{
	return (from & l->mask) == (l->addr & l->mask);
}

/* An interface whose network the sender is on, or NULL. */
static const struct lif *interface_of(in_addr_t from)
{
	int i;

	for (i = 0; i < nifs; i++)
		if (on_network_of(&ifs[i], from))
			return &ifs[i];
	return NULL;
}

static void answer(const unsigned char *p, int len, const struct sockaddr_in *from)
{
	static long long window_start;
	static int window_count;
	unsigned char b[PKTMAX];
	char name[NAMEMAX];
	const struct lif *l = interface_of(from->sin_addr.s_addr);
	int questions, off = 12, q, answers = 0, extra = 0, n, legacy, qend, broken = 0, i;
	struct sockaddr_in to;
	long long now;

	if (!l || len < 12 || (p[2] & 0xf8))	/* not from our network, too short, or not a plain question */
		return;
	/* Any number of questions: Home Assistant asks for some two hundred
	 * service types in one packet. Each one read takes at least five bytes
	 * of the packet, so the packet's length bounds the loop. */
	questions = p[4] << 8 | p[5];
	if (questions < 1)
		return;
	for (q = 0; q < questions; q++) {
		int type, class;

		/* a packet that ends early or goes wrong here: what was asked
		 * before that point is still answered, but not in the form that
		 * copies the questions back */
		if (read_name(p, len, &off, name, sizeof(name)) < 0 || off + 4 > len) {
			broken = 1;
			break;
		}
		type = p[off] << 8 | p[off + 1];
		class = (p[off + 2] << 8 | p[off + 3]) & 0x7fff;
		off += 4;
		if (class != 1 && class != 255)
			continue;
		if (!strcmp(name, s_meta) && (type == T_PTR || type == T_ANY)) {
			answers |= W_META;
		} else if (!strcmp(name, s_type) && (type == T_PTR || type == T_ANY)) {
			answers |= W_TYPE;
			extra |= W_SRV | W_TXT | W_A;
		} else if (!strcmp(name, s_inst)) {
			if (type == T_SRV || type == T_ANY)
				answers |= W_SRV;
			if (type == T_TXT || type == T_ANY)
				answers |= W_TXT;
			if (answers & W_SRV)
				extra |= W_A;
		} else if (!strcmp(name, s_host) && (type == T_A || type == T_ANY)) {
			answers |= W_A;
		}
	}
	qend = off;
	if (!answers)
		return;
	now = now_ms();
	if (now - window_start >= 1000) {
		window_start = now;
		window_count = 0;
	}
	if (++window_count > ANSWERS_PER_SECOND)
		return;
	legacy = ntohs(from->sin_port) != MDNS_PORT;
	if (legacy && broken)
		return;
	memset(b, 0, 12);
	b[2] = 0x84;
	n = 12;
	if (legacy) {
		/* an ordinary resolver: its number and its questions back, then the answers */
		if (qend > PKTMAX / 2)
			return;
		b[0] = p[0];
		b[1] = p[1];
		b[4] = p[4];
		b[5] = p[5];
		memcpy(b + 12, p + 12, qend - 12);
		n = qend;
	}
	if (legacy) {
		to = *from;
	} else {
		memset(&to, 0, sizeof(to));
		to.sin_family = AF_INET;
		to.sin_port = htons(MDNS_PORT);
		to.sin_addr.s_addr = inet_addr(MDNS_GROUP);
	}
	for (i = 0; i < nifs; i++) {
		int m;

		if (!on_network_of(&ifs[i], from->sin_addr.s_addr))
			continue;
		m = put_records(b, n, answers, extra, ifs[i].addr, 0, legacy);
		if (m < 0)
			return;
		if (legacy)
			send_from(&ifs[i], b, m, &to);
		else
			send_on(&ifs[i], b, m, &to);
	}
}

/* As much of the text as fits. What is cut short fails the checks below. */
static void keep(char *to, size_t size, const char *from)
{
	size_t n = strlen(from);

	if (n >= size)
		n = size - 1;
	memcpy(to, from, n);
	to[n] = 0;
}

/* id=, name=, firmware= from the info file; 0 when all three are usable. */
static int read_info(const char *path)
{
	FILE *f = fopen(path, "r");
	char line[128];
	size_t i;

	if (!f)
		return -1;
	unit_id[0] = unit_name[0] = unit_fw[0] = 0;
	while (fgets(line, sizeof(line), f)) {
		line[strcspn(line, "\r\n")] = 0;
		if (!strncmp(line, "id=", 3))
			keep(unit_id, sizeof(unit_id), line + 3);
		else if (!strncmp(line, "name=", 5))
			keep(unit_name, sizeof(unit_name), line + 5);
		else if (!strncmp(line, "firmware=", 9))
			keep(unit_fw, sizeof(unit_fw), line + 9);
	}
	fclose(f);
	if (strlen(unit_id) != 12 || !unit_name[0] || strlen(unit_name) > 40 || !unit_fw[0] || strlen(unit_fw) > 24)
		return -1;
	for (i = 0; unit_id[i]; i++)
		if (!isxdigit((unsigned char)unit_id[i]))
			return -1;
	for (i = 0; unit_name[i]; i++)
		if (!(islower((unsigned char)unit_name[i]) || isdigit((unsigned char)unit_name[i]) || unit_name[i] == '-'))
			return -1;
	for (i = 0; unit_fw[i]; i++)
		if (!(isalnum((unsigned char)unit_fw[i]) || unit_fw[i] == '-' || unit_fw[i] == '.'))
			return -1;
	return 0;
}

int main(int argc, char **argv)
{
	static const gid_t groups[] = { 3003 };	/* inet */
	struct sockaddr_in a;
	struct sigaction sa;
	int one = 1, ttl = 255, id, announces = 0, was_unclaimed = -1;
	long long next_look = 0, next_announce = 0;

	if (argc != 5 && argc != 6) {
		fprintf(stderr, "usage: mdnsd <user id> <info file> <control port> <stream port> [<unclaimed flag file>]\n");
		return 1;
	}
	id = atoi(argv[1]);
	if (argc == 6)
		unclaimed_file = argv[5];
	control_port = atoi(argv[3]);
	stream_port = atoi(argv[4]);
	if (control_port < 1 || control_port > 65535 || stream_port < 1 || stream_port > 65535) {
		fprintf(stderr, "mdnsd: the ports must be 1 to 65535\n");
		return 1;
	}
	sock = socket(AF_INET, SOCK_DGRAM, 0);
	setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
#ifdef SO_REUSEPORT
	setsockopt(sock, SOL_SOCKET, SO_REUSEPORT, &one, sizeof(one));
#endif
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(MDNS_PORT);
	if (sock < 0 || bind(sock, (struct sockaddr *)&a, sizeof(a)) < 0) {
		perror("mdnsd: bind");
		return 1;
	}
	setsockopt(sock, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, sizeof(ttl));
	setsockopt(sock, IPPROTO_IP, IP_TTL, &ttl, sizeof(ttl));
	/* our own packets also go to programs on this machine (a test camera and
	 * its Home Assistant may share one); what comes back to us is a response
	 * and is ignored */
	setsockopt(sock, IPPROTO_IP, IP_MULTICAST_LOOP, &one, sizeof(one));
	if (id > 0 && (setgroups(1, groups) < 0 || setgid(id) < 0 || setuid(id) < 0 || getuid() != (uid_t)id ||
		       geteuid() != (uid_t)id || setuid(0) == 0)) {
		fprintf(stderr, "mdnsd: could not give up root\n");
		return 1;
	}
	memset(&sa, 0, sizeof(sa));
	sa.sa_handler = on_term;
	sigaction(SIGTERM, &sa, NULL);
	sigaction(SIGINT, &sa, NULL);

	while (read_info(argv[2]) < 0) {
		if (leaving)
			return 0;
		sleep(2);
	}
	snprintf(s_inst, sizeof(s_inst), "%s.%s", unit_name, s_type);
	snprintf(s_host, sizeof(s_host), "%s.local", unit_name);
	l_meta = wire_name(w_meta, sizeof(w_meta), s_meta);
	l_type = wire_name(w_type, sizeof(w_type), s_type);
	l_inst = wire_name(w_inst, sizeof(w_inst), s_inst);
	l_host = wire_name(w_host, sizeof(w_host), s_host);
	if (l_meta < 0 || l_type < 0 || l_inst < 0 || l_host < 0) {
		fprintf(stderr, "mdnsd: the name does not fit\n");
		return 1;
	}
	fprintf(stderr, "mdnsd: answering for %s.local as user %d; service _cloudcam._tcp on port %d\n", unit_name,
		(int)getuid(), control_port);

	while (!leaving) {
		static unsigned char p[RXMAX];
		struct sockaddr_in from;
		socklen_t fl = sizeof(from);
		struct timeval wait = { 0, 500000 };
		fd_set fds;
		long long now = now_ms();
		int n;

		if (now >= next_look) {
			next_look = now + 3000;
			int is_unclaimed = access(unclaimed_file, F_OK) == 0;

			/* a new address, or claimed where it was not (or the other way): say so */
			if (look_at_interfaces() || is_unclaimed != was_unclaimed) {
				announces = 3;
				next_announce = now;
			}
			was_unclaimed = is_unclaimed;
		}
		if (announces && now >= next_announce) {
			announce(0);
			announces--;
			next_announce = now + 1000;
		}
		FD_ZERO(&fds);
		FD_SET(sock, &fds);
		if (select(sock + 1, &fds, NULL, NULL, &wait) <= 0)
			continue;
		n = recvfrom(sock, p, sizeof(p), 0, (struct sockaddr *)&from, &fl);
		if (n >= 12 && fl >= sizeof(from) && from.sin_family == AF_INET && !(p[2] & 0x80))
			answer(p, n, &from);
	}
	announce(1);
	fprintf(stderr, "mdnsd: said goodbye\n");
	return 0;
}
