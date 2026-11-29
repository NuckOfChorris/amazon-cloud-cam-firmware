/*
 * h264serve: turn the video chip's "qbox" stream on stdin into plain H.264
 * (Annex-B byte stream) and hand it to every TCP client that connects.
 *
 *   gstrun 0 "gc6500v4l2src ... ! video/x-qbox,... ! fdsink fd=1" | h264serve <port>
 *
 * A qbox is: 4-byte big-endian size, "qbox", 4 bytes version/flags, 2 bytes
 * sample type, 2 bytes stream id, 4 bytes flags, 8 bytes time stamp (90 kHz),
 * then optionally a "qmed" box (its own 4-byte size first), then the payload.
 * For video the payload is one H.264 access unit with start codes.
 *
 * A new client is given nothing until the next key frame, then the stored
 * SPS and PPS followed by that frame, so that any decoder can start. Prefix
 * NAL units (type 14, the chip's temporal-layer marks) are left out. A client
 * that cannot take a frame within two seconds is dropped; the chip is never
 * held up. If the chip sends nothing for 15 seconds the whole process group
 * is ended, so that init starts the pipeline again.
 *
 * Only clients on one of the camera's own local networks are served: the
 * client's address must lie in the subnet of the interface the connection
 * came in on. No address is written down anywhere; it follows whatever
 * address and mask the camera has at the time (DHCP on Wi-Fi, link-local on
 * the cable).
 *
 * Static, glibc. Build: native/build.sh.
 */
#include <errno.h>
#include <fcntl.h>
#include <ifaddrs.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define MAXBOX (2 * 1024 * 1024)
#define MAXCLIENTS 8

static unsigned char box[MAXBOX], out[MAXBOX + 1024], sps[256], pps[256];
static int sps_len, pps_len;
static struct {
	int fd;
	int started;
} clients[MAXCLIENTS];
static unsigned long frames, keyframes, bytes_out;
static long last_frame_ms;

static unsigned int be32(const unsigned char *p)
{
	return ((unsigned int)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
}

static int read_full(int fd, unsigned char *p, size_t n)
{
	while (n) {
		ssize_t r = read(fd, p, n);

		if (r == 0)
			return 0;
		if (r < 0) {
			if (errno == EINTR)
				continue;
			return -1;
		}
		p += r;
		n -= r;
	}
	return 1;
}

static long now_ms(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

/* The whole buffer within two seconds, however slowly the client takes it. */
static int send_all(int fd, const unsigned char *p, size_t n)
{
	long deadline = now_ms() + 2000;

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

/* Copy the access unit to out[] without type 14 NAL units; note SPS, PPS, IDR. */
static size_t filter(const unsigned char *p, size_t n, int *is_key)
{
	size_t i = 0, o = 0, start = 0, nal = 0;
	int have = 0;

	*is_key = 0;
	for (;; i++) {
		int at_code = i + 4 <= n && p[i] == 0 && p[i + 1] == 0 && p[i + 2] == 0 && p[i + 3] == 1;

		if (at_code || i >= n) {
			if (have) {
				int type = p[nal] & 0x1f;
				size_t len = i - start;

				if (type == 5)
					*is_key = 1;
				if (type == 7 && len <= sizeof(sps)) {
					memcpy(sps, p + start, len);
					sps_len = len;
				}
				if (type == 8 && len <= sizeof(pps)) {
					memcpy(pps, p + start, len);
					pps_len = len;
				}
				if (type != 14) {
					memcpy(out + o, p + start, len);
					o += len;
				}
			}
			if (i >= n)
				break;
			start = i;
			nal = i + 4;
			have = 1;
			i += 3;
		}
	}
	return o;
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

static void accept_client(int lfd)
{
	struct timeval tv = { 1, 0 };
	int fd = accept(lfd, NULL, NULL), i, one = 1;

	if (fd < 0)
		return;
	if (!peer_is_local(fd)) {
		fprintf(stderr, "h264serve: refused a client that is not on a local network\n");
		close(fd);
		return;
	}
	for (i = 0; i < MAXCLIENTS; i++)
		if (clients[i].fd < 0)
			break;
	if (i == MAXCLIENTS) {
		close(fd);
		return;
	}
	setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
	setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	clients[i].fd = fd;
	clients[i].started = 0;
	fprintf(stderr, "h264serve: client %d connected\n", i);
}

int main(int argc, char **argv)
{
	struct sockaddr_in a;
	int lfd, i, one = 1, port = argc > 1 ? atoi(argv[1]) : 8554;

	signal(SIGPIPE, SIG_IGN);
	for (i = 0; i < MAXCLIENTS; i++)
		clients[i].fd = -1;
	lfd = socket(AF_INET, SOCK_STREAM, 0);
	setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(port);
	if (bind(lfd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(lfd, 4) < 0) {
		perror("h264serve: listen");
		return 1;
	}
	fcntl(lfd, F_SETFL, O_NONBLOCK);
	fprintf(stderr, "h264serve: listening on port %d\n", port);
	last_frame_ms = now_ms();

	for (;;) {
		unsigned int size, off;
		size_t n;
		int key, r;
		fd_set fds;

		struct timeval wait = { 1, 0 };

		/* wait for the chip or for a new client */
		FD_ZERO(&fds);
		FD_SET(0, &fds);
		FD_SET(lfd, &fds);
		r = select(lfd + 1, &fds, NULL, NULL, &wait);
		if (r < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		/* 60 s for the chip to start, 15 s between frames after that */
		if (now_ms() - last_frame_ms > (frames ? 15000 : 60000)) {
			fprintf(stderr, "h264serve: no data from the chip, ending the pipeline\n");
			kill(0, SIGTERM);
			return 1;
		}
		if (r == 0)
			continue;
		if (FD_ISSET(lfd, &fds))
			accept_client(lfd);
		if (!FD_ISSET(0, &fds))
			continue;

		r = read_full(0, box, 8);
		if (r <= 0)
			break;
		size = be32(box);
		if (memcmp(box + 4, "qbox", 4) || size < 28 || size > MAXBOX) {
			fprintf(stderr, "h264serve: lost the box framing (size %u)\n", size);
			return 1;
		}
		if (read_full(0, box + 8, size - 8) <= 0)
			break;
		if (box[12] != 0 || box[13] != 2)	/* sample type 2: H.264 */
			continue;
		off = 28;
		if (off + 8 <= size && !memcmp(box + off + 4, "qmed", 4))
			off += be32(box + off);
		if (off >= size)
			continue;
		n = filter(box + off, size - off, &key);
		frames++;
		keyframes += key;
		last_frame_ms = now_ms();
		for (i = 0; i < MAXCLIENTS; i++) {
			int fd = clients[i].fd, bad = 0;

			if (fd < 0)
				continue;
			if (!clients[i].started) {
				if (!key || !sps_len || !pps_len)
					continue;
				/* the key frame may not carry them itself; twice does no harm */
				bad = send_all(fd, sps, sps_len) || send_all(fd, pps, pps_len);
				clients[i].started = 1;
			}
			if (!bad)
				bad = send_all(fd, out, n);
			if (bad) {
				fprintf(stderr, "h264serve: client %d dropped (%lu frames, %lu key, %lu bytes sent so far)\n",
					i, frames, keyframes, bytes_out);
				close(fd);
				clients[i].fd = -1;
			} else {
				bytes_out += n;
			}
		}
	}
	fprintf(stderr, "h264serve: input ended after %lu frames\n", frames);
	return 0;
}
