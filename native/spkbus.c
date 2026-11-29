/*
 * spkbus: keeps the speaker's sound device running at 16 kHz, for good, and
 * plays into it whatever is sent to its socket (silence when nothing is).
 *
 *   spkbus <user id> [<socket path>]
 *
 * Why: the video chip's echo canceller takes what the speaker is saying
 * from the amplifier chip's bus, at the microphone's rate, 16 kHz. With the
 * canceller on (aec=true on gc6500alsasrc) the microphone runs on that bus's
 * clock and stops when it stops (docs/reports/2026-11-29-speaker.md, section
 * "11:27"). So the bus has to run all the time, and nothing else may open
 * the device: speak hands its sound to this program instead.
 *
 * The register correction: 16 kHz is one of the rates at which the kernel's
 * driver for the amplifier chip (TLV320DAC3100) leaves the chip on the wrong
 * clock source when a stream starts (register page 0/4 reads 0x01, clock
 * from the bit clock pin, which this chip itself has to make: nothing
 * moves). The kernel takes no module of ours, so the driver cannot be
 * mended. This program watches whether samples leave the device; when they
 * do not, it writes the two clock bits of that register back to 0 (clock
 * from the master clock pin) straight on the I2C bus, past the driver, and
 * says so in its log. The owner allowed that on 29 Nov 2026. It happens once
 * after the start; the stream is never closed, so the driver has no reason
 * to write the register again. If five corrections in a row do not get the
 * samples moving, this program ends and frees the device (speak then plays
 * at 44.1 kHz by itself, as before).
 *
 * The hiss: with the device always running, the amplifier's output stage is
 * always on, and the owner heard a constant quiet hiss from the speaker
 * (29 Nov 2026). So that stage is muted ("Spkr driver mute", a plain
 * register bit, nothing to do with the clocks) whenever no client has been
 * connected for a second, and unmuted the moment one connects.
 *
 * Clients (speak) connect to the socket and send one letter and then 16-bit
 * samples, one channel, 16 kHz: see sound.h. Up to four at a time are added
 * together. The connection is closed when a client has ended and its sound
 * has been handed to the device.
 *
 * Started as root (I2C bus, the device, the socket), then runs as the given
 * user with group "audio" only. Static, glibc. Build: native/build.sh.
 */
#include <grp.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <linux/i2c-dev.h>

#include "sound.h"

#define TARGET (2 * PERIOD)	/* frames kept waiting in the device: 96 ms */
#define MAXC 4
#define CBUF (8 * PERIOD)	/* samples held for one client */

struct client {
	int fd;			/* -1: free */
	char mode;		/* 0 until its letter has come, then 'F' or 'L' */
	int ended;		/* the sender has closed */
	int primed;		/* live sound: enough is waiting to start playing */
	int have_half;		/* one byte of a sample has come, the other not yet */
	unsigned char half;
	short buf[CBUF];
	int n;
	unsigned long played, dropped;
};

static struct client clients[MAXC];
static int pcm = -1, i2c = -1, lfd = -1, ctl = -1;
static int speaker = -1;		/* 1: the output stage is unmuted, 0: muted, -1: not set yet */
static unsigned long long written;	/* frames handed to the device */
static unsigned long xruns;

/* Milliseconds on the clock that only runs forward. "long long": a 32-bit
 * long, which is what this camera has, overflows after 24.86 days. */
static long long now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

/* ---- the amplifier chip's clock register, past the kernel driver ---- */

static int rd(unsigned char reg)
{
	unsigned char v;

	if (write(i2c, &reg, 1) != 1 || read(i2c, &v, 1) != 1)
		return -1;
	return v;
}

static int wr(unsigned char reg, unsigned char val)
{
	unsigned char b[2] = { reg, val };

	return write(i2c, b, 2) == 2 ? 0 : -1;
}

/* The chip's registers are in pages chosen by register 0, and the driver
 * keeps its own idea of the page: put back whatever page was in force. */
static void correct_clock(void)
{
	int page, v;

	if (i2c < 0)
		return;
	page = rd(0);
	if (page < 0) {
		fprintf(stderr, "spkbus: the amplifier chip does not answer on the I2C bus\n");
		return;
	}
	if (page != 0 && wr(0, 0) < 0)
		return;
	v = rd(4);
	if (v >= 0 && (v & 0x03) == 0x01) {
		if (wr(4, v & ~0x03) == 0)
			fprintf(stderr, "spkbus: clock register (page 0, register 4) was 0x%02x, written 0x%02x\n",
				v, v & ~0x03);
	} else {
		fprintf(stderr, "spkbus: clock register (page 0, register 4) reads 0x%02x: left alone\n", v);
	}
	if (page != 0 && wr(0, page) < 0)
		fprintf(stderr, "spkbus: WARNING: could not put register page %d back\n", page);
}

/* ---- the amplifier's output stage ---- */

static void speaker_on(int on)
{
	if (ctl < 0 || speaker == on)
		return;
	/* the control is 1 for "not muted" */
	if (set_control(ctl, "Spkr driver mute", on) < 0)
		perror("spkbus: output stage mute");
	speaker = on;
}

/* ---- clients ---- */

static void take_new_client(void)
{
	int fd = accept(lfd, NULL, NULL), i, small = 4096;

	if (fd < 0)
		return;
	for (i = 0; i < MAXC && clients[i].fd >= 0; i++)
		;
	if (i == MAXC) {
		close(fd);
		return;
	}
	fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
	/* little waiting in the socket, so that a sender is done when its sound is */
	setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &small, sizeof(small));
	memset(&clients[i], 0, sizeof(clients[i]));
	clients[i].fd = fd;
	speaker_on(1);
}

static void read_client(struct client *c)
{
	unsigned char raw[2 * PERIOD];
	int want, i;
	ssize_t r;

	if (c->ended)
		return;
	if (!c->mode) {
		char m;

		r = read(c->fd, &m, 1);
		if (r == 1 && (m == 'F' || m == 'L'))
			c->mode = m;
		else if (r == 0 || r == 1 || (errno != EAGAIN && errno != EINTR))
			c->ended = 1;
		if (!c->mode)
			return;
	}
	for (;;) {
		/* a file: no more than is about to be played, so that the sender
		 * waits. Live sound: all there is; too much of it is cut below */
		want = (c->mode == 'F' ? 2 * PERIOD : CBUF) - c->n;
		if (want <= 0)
			break;
		if (want > PERIOD)
			want = PERIOD;
		r = read(c->fd, raw, 2 * want - c->have_half);
		if (r == 0 || (r < 0 && errno != EAGAIN && errno != EINTR)) {
			c->ended = 1;
			break;
		}
		if (r < 0)
			break;
		i = 0;
		if (c->have_half && r > 0) {
			c->buf[c->n++] = (short)(c->half | raw[0] << 8);
			c->have_half = 0;
			i = 1;
		}
		for (; i + 1 < r; i += 2)
			c->buf[c->n++] = (short)(raw[i] | raw[i + 1] << 8);
		if (i < r) {
			c->half = raw[i];
			c->have_half = 1;
		}
	}
	if (c->mode == 'L' && c->n > 5 * PERIOD) {
		/* live sound has piled up (it came in a burst): keep the newest */
		int drop = c->n - 3 * PERIOD;

		memmove(c->buf, c->buf + drop, (c->n - drop) * sizeof(short));
		c->n -= drop;
		c->dropped += drop;
	}
}

/* One page for the device: every client's next samples added together. */
static void mix(short *out)
{
	static int sum[PERIOD];
	int i, k;

	memset(sum, 0, sizeof(sum));
	for (k = 0; k < MAXC; k++) {
		struct client *c = &clients[k];
		int n;

		if (c->fd < 0)
			continue;
		if (c->mode == 'L' && !c->primed) {
			/* live sound comes in small pieces at uneven times: wait
			 * until two pages are there, then keep going */
			if (c->n < 2 * PERIOD && !c->ended)
				continue;
			c->primed = 1;
		}
		n = c->n < PERIOD ? c->n : PERIOD;
		for (i = 0; i < n; i++)
			sum[i] += c->buf[i];
		memmove(c->buf, c->buf + n, (c->n - n) * sizeof(short));
		c->n -= n;
		c->played += n;
		if (!c->n)
			c->primed = 0;
		if (c->ended && !c->n) {
			fprintf(stderr, "spkbus: a sound ended (%lu samples played%s", c->played,
				c->mode == 'L' ? ", live" : "");
			if (c->dropped)
				fprintf(stderr, ", %lu dropped as late", c->dropped);
			fprintf(stderr, ")\n");
			close(c->fd);
			c->fd = -1;
		}
	}
	for (i = 0; i < PERIOD; i++) {
		int v = sum[i] > 32767 ? 32767 : sum[i] < -32768 ? -32768 : sum[i];

		out[2 * i] = out[2 * i + 1] = v;
	}
}

/* ---- the device ---- */

static void write_page(const short *page)
{
	struct snd_xferi x;
	int tries = 0;

	for (;;) {
		x.result = 0;
		x.buf = (void *)page;
		x.frames = PERIOD;
		if (ioctl(pcm, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x) == 0)
			break;
		/* the device ran dry (EPIPE): start it again and go on */
		if ((errno != EPIPE && errno != EINTR) || ++tries > 3 || ioctl(pcm, SNDRV_PCM_IOCTL_PREPARE) < 0) {
			perror("spkbus: writing to the sound device");
			exit(1);
		}
		if (++xruns <= 20 || xruns % 500 == 0)
			fprintf(stderr, "spkbus: the device ran dry (%lu times so far)\n", xruns);
	}
	written += PERIOD;
}

int main(int argc, char **argv)
{
	static short page[2 * PERIOD];
	const char *path = argc > 2 ? argv[2] : BUS_SOCKET;
	int id = argc > 1 ? atoi(argv[1]) : 0, i, corrections = 0, running = 0, busy;
	struct sockaddr_un sa;
	unsigned long long left = 0, last_left = 0;
	long long moved_ms, last_correction = 0, busy_ms;

	if (argc < 2) {
		fprintf(stderr, "usage: spkbus <user id> [<socket path>]\n");
		return 2;
	}
	signal(SIGPIPE, SIG_IGN);
	for (i = 0; i < MAXC; i++)
		clients[i].fd = -1;

	i2c = open("/dev/i2c-0", O_RDWR);
	if (i2c < 0 || ioctl(i2c, I2C_SLAVE_FORCE, 0x18) < 0) {
		perror("spkbus: /dev/i2c-0, address 0x18 (no clock correction possible)");
		if (i2c >= 0)
			close(i2c);
		i2c = -1;
	}
	ctl = open("/dev/snd/controlC0", O_RDWR);
	if (ctl < 0 || set_control(ctl, "Speaker Analog Volume Switch", 1) < 0)
		perror("spkbus: output switch");
	pcm = open_playback(BUS_RATE, 1);
	if (pcm < 0)
		pcm = open_playback(BUS_RATE, 0);
	if (pcm < 0) {
		perror("spkbus: the sound device");
		return 1;
	}

	lfd = socket(AF_UNIX, SOCK_STREAM, 0);
	memset(&sa, 0, sizeof(sa));
	sa.sun_family = AF_UNIX;
	if (strlen(path) >= sizeof(sa.sun_path)) {
		fprintf(stderr, "spkbus: socket path too long\n");
		return 1;
	}
	strcpy(sa.sun_path, path);
	unlink(path);
	if (lfd < 0 || bind(lfd, (struct sockaddr *)&sa, sizeof(sa)) < 0 || listen(lfd, 4) < 0) {
		perror("spkbus: socket");
		return 1;
	}
	fcntl(lfd, F_SETFL, fcntl(lfd, F_GETFL) | O_NONBLOCK);
	if (id > 0) {
		gid_t audio = 1005;

		/* the socket is for our own user only */
		if (chown(path, id, id) < 0 || chmod(path, 0600) < 0)
			perror("spkbus: socket owner");
		if (setgroups(1, &audio) < 0 || setgid(id) < 0 || setuid(id) < 0 ||
		    getuid() != (uid_t)id || geteuid() != (uid_t)id || setuid(0) == 0) {
			fprintf(stderr, "spkbus: could not give up root\n");
			return 1;
		}
	}
	fprintf(stderr, "spkbus: the speaker device is open at %d Hz; listening on %s\n", BUS_RATE, path);

	moved_ms = busy_ms = now_ms();
	for (;;) {
		long waiting = 0;
		long long t;

		take_new_client();
		for (busy = i = 0; i < MAXC; i++)
			if (clients[i].fd >= 0) {
				read_client(&clients[i]);
				busy = 1;
			}

		/* how much is still waiting in the device, and so how much has left */
		if (written && ioctl(pcm, SNDRV_PCM_IOCTL_DELAY, &waiting) < 0) {
			if (errno == EPIPE) {
				if (++xruns <= 20 || xruns % 500 == 0)
					fprintf(stderr, "spkbus: the device ran dry (%lu times so far)\n", xruns);
				ioctl(pcm, SNDRV_PCM_IOCTL_PREPARE);
			}
			waiting = 0;
		}
		t = now_ms();
		if (busy)
			busy_ms = t;
		else if (t - busy_ms > 1000)
			speaker_on(0);		/* nothing to say: no hiss */
		left = written > (unsigned long long)(waiting > 0 ? waiting : 0) ? written - waiting : 0;
		if (left != last_left || !written) {
			last_left = left;
			moved_ms = t;
			if (written && !running) {
				running = 1;
				corrections = 0;
				fprintf(stderr, "spkbus: samples are leaving the device\n");
			}
		} else if (t - moved_ms > 300 && t - last_correction > 1000) {
			/* nothing has left for a third of a second: the clock is not there */
			if (running)
				fprintf(stderr, "spkbus: the samples have stopped moving\n");
			running = 0;
			if (++corrections > 5) {
				fprintf(stderr, "spkbus: five corrections did not start the clock: giving up the device\n");
				speaker_on(1);
				return 1;
			}
			correct_clock();
			last_correction = t;
		}

		if (waiting <= TARGET) {
			mix(page);
			write_page(page);
		} else {
			usleep(8000);
		}
	}
}
