/*
 * speak: play sound through the camera's speaker.
 *
 *   speak [--volume 0..100] [--gain 0..3] <file.wav>
 *   speak [--volume 0..100] [--gain 0..3] --raw <rate> <channels> -      (16-bit samples on stdin)
 *
 * Two ways out, chosen by itself:
 *
 *   - Through spkbus, when that is running (its socket answers): the sound
 *     is made 16 kHz, one channel, and handed over. spkbus keeps the speaker
 *     device open at 16 kHz all the time, which the video chip's echo
 *     canceller needs (native/spkbus.c). Sound from stdin given with --raw
 *     is taken to be live (somebody talking through the stream) and marked
 *     so; anything else is played whole.
 *   - Straight to the device, at 44.1 kHz, when spkbus is not there. Why
 *     44.1: the kernel's driver for the speaker amplifier (TLV320DAC3100)
 *     switches the chip to the wrong clock source whenever a stream starts
 *     at 8, 16, 32 or 48 kHz, and then no sample ever leaves
 *     (docs/reports/2026-11-29-speaker.md). At 11.025, 22.05 and 44.1 kHz
 *     the driver takes its PLL path, where that mistake does nothing.
 *
 * Input: a WAV file with 16-bit samples, one or two channels, any rate; or
 * the same as bare samples on stdin with --raw.
 *
 * Volume: --volume, or the number in /data/bench/settings/speaker-volume
 * (which speakd writes), or 60 (the owner, 29 Nov 2026: 70 a little
 * distorted, 50 fine but a little quiet).
 * It sets the amplifier chip's digital volume ("DAC Volume Control"): 100 is
 * the chip's 0 dB, each point less is 0.4 dB less, 0 is silence. --gain sets
 * the amplifier stage ("Spkr Driver Gain": 0 to 3 for 6, 12, 18, 24 dB); the
 * kernel's own setting is 3 and it is left alone unless asked. The output
 * switch ("Speaker Analog Volume Switch") is turned on, because without it
 * the driver has no path to the speaker.
 *
 * No ALSA library: plain ioctls on /dev/snd/pcmC0D0p and controlC0, which
 * belong to group "audio", so this needs neither root nor anything else.
 *
 * Static, glibc. Build: native/build.sh.
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/un.h>

#include "sound.h"

static int out_rate = 44100;
static int pcm = -1;		/* the device itself, or */
static int bus = -1;		/* the socket to spkbus */
static short out[PERIOD * 2];
static int out_n, out_chunk = PERIOD;
static unsigned long frames_out;

/* ---- mixer ---- */

static void set_up_mixer(int volume, int gain)
{
	int fd = open("/dev/snd/controlC0", O_RDWR);

	if (fd < 0) {
		perror("speak: /dev/snd/controlC0");
		exit(1);
	}
	if (set_control(fd, "Speaker Analog Volume Switch", 1) < 0)
		perror("speak: output switch");
	/* spkbus mutes the output stage while nothing plays; 1 is "not muted" */
	if (set_control(fd, "Spkr driver mute", 1) < 0)
		perror("speak: output stage mute");
	/* control 127 is 0 dB, half a dB a step; 0 on the control is -63.5 dB */
	if (set_control(fd, "DAC Volume Control", volume <= 0 ? 0 : 47 + volume * 4 / 5) < 0)
		perror("speak: volume");
	if (gain >= 0 && set_control(fd, "Spkr Driver Gain", gain) < 0)
		perror("speak: amplifier gain");
	close(fd);
}

/* ---- the way out ---- */

static int open_bus(char mode)
{
	const char *path = getenv("SPKBUS") ? getenv("SPKBUS") : BUS_SOCKET;
	struct sockaddr_un sa;
	int fd, small = 4096;

	if (strlen(path) >= sizeof(sa.sun_path))
		return -1;
	fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0)
		return -1;
	memset(&sa, 0, sizeof(sa));
	sa.sun_family = AF_UNIX;
	strcpy(sa.sun_path, path);
	/* little waiting in the socket: we are done when the sound is */
	setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &small, sizeof(small));
	if (connect(fd, (struct sockaddr *)&sa, sizeof(sa)) < 0 || write(fd, &mode, 1) != 1) {
		close(fd);
		return -1;
	}
	return fd;
}

static void flush(void)
{
	struct snd_xferi x;
	int tries = 0;

	if (!out_n)
		return;
	if (bus >= 0) {
		const char *p = (const char *)out;
		size_t left = out_n * sizeof(short);

		while (left) {
			ssize_t w = write(bus, p, left);

			if (w < 0 && errno == EINTR)
				continue;
			if (w <= 0) {
				perror("speak: handing the sound to spkbus");
				exit(1);
			}
			p += w;
			left -= w;
		}
		frames_out += out_n;
		out_n = 0;
		return;
	}
	for (;;) {
		x.result = 0;
		x.buf = out;
		x.frames = out_n;
		if (ioctl(pcm, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x) == 0)
			break;
		/* the device ran dry (EPIPE): start it again and go on */
		if ((errno != EPIPE && errno != EINTR) || ++tries > 3 || ioctl(pcm, SNDRV_PCM_IOCTL_PREPARE) < 0) {
			perror("speak: writing to the sound device");
			exit(1);
		}
	}
	frames_out += out_n;
	out_n = 0;
}

static void put(int l, int r)
{
	if (bus >= 0) {
		out[out_n] = (l + r) / 2;	/* one channel */
	} else {
		out[2 * out_n] = l;
		out[2 * out_n + 1] = r;
	}
	if (++out_n == out_chunk)
		flush();
}

static void silence(int ms)
{
	int n = out_rate * ms / 1000;

	while (n-- > 0)
		put(0, 0);
}

/* ---- input ---- */

static int read_full(int fd, void *buf, size_t n)
{
	size_t got = 0;

	while (got < n) {
		ssize_t r = read(fd, (char *)buf + got, n - got);

		if (r < 0 && errno == EINTR)
			continue;
		if (r <= 0)
			break;
		got += r;
	}
	return got;
}

static unsigned int le32(const unsigned char *p)
{
	return p[0] | p[1] << 8 | p[2] << 16 | (unsigned int)p[3] << 24;
}

/* Reads the WAV header up to the start of the samples. */
static int wav_header(int fd, int *rate, int *channels)
{
	unsigned char h[12], c[8], fmt[16];
	int have_fmt = 0;

	if (read_full(fd, h, 12) != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4))
		return -1;
	for (;;) {
		unsigned int size;

		if (read_full(fd, c, 8) != 8)
			return -1;
		size = le32(c + 4);
		if (!memcmp(c, "data", 4))
			return have_fmt ? 0 : -1;
		if (!memcmp(c, "fmt ", 4) && size >= 16) {
			if (read_full(fd, fmt, 16) != 16)
				return -1;
			if ((fmt[0] | fmt[1] << 8) != 1 || (fmt[14] | fmt[15] << 8) != 16)
				return -1;	/* not plain 16-bit samples */
			*channels = fmt[2] | fmt[3] << 8;
			*rate = le32(fmt + 4);
			have_fmt = 1;
			size -= 16;
		}
		size += size & 1;
		while (size) {
			unsigned char skip[256];
			unsigned int n = size < sizeof(skip) ? size : sizeof(skip);

			if (read_full(fd, skip, n) != (int)n)
				return -1;
			size -= n;
		}
	}
}

int main(int argc, char **argv)
{
	int volume = -1, gain = -1, rate = 0, channels = 0, in = -1, a = 1, raw = 0;
	unsigned long long phase = 0, step;	/* 32.32 fixed point, in input frames */
	short buf[2048];
	int pl = 0, pr = 0, have_prev = 0, n, i, chunk;
	long long sum_l = 0, sum_r = 0;
	int sum_n = 0;
	unsigned long frames_in = 0;
	const char *path;

	while (a < argc && argv[a][0] == '-' && argv[a][1] == '-') {
		if (!strcmp(argv[a], "--volume") && a + 1 < argc) {
			volume = atoi(argv[a + 1]);
			a += 2;
		} else if (!strcmp(argv[a], "--gain") && a + 1 < argc) {
			gain = atoi(argv[a + 1]);
			a += 2;
		} else if (!strcmp(argv[a], "--raw") && a + 2 < argc) {
			rate = atoi(argv[a + 1]);
			channels = atoi(argv[a + 2]);
			raw = 1;
			a += 3;
		} else {
			break;
		}
	}
	if (a >= argc || gain > 3) {
		fprintf(stderr, "usage: speak [--volume 0..100] [--gain 0..3] <file.wav>\n"
				"       speak [--volume 0..100] [--gain 0..3] --raw <rate> <channels> -\n");
		return 2;
	}
	path = argv[a];
	in = strcmp(path, "-") ? open(path, O_RDONLY) : 0;
	if (in < 0) {
		perror(path);
		return 1;
	}
	if (!rate && wav_header(in, &rate, &channels) < 0) {
		fprintf(stderr, "speak: %s is not a WAV file with 16-bit samples\n", path);
		return 1;
	}
	if (rate < 4000 || rate > 96000 || channels < 1 || channels > 2) {
		fprintf(stderr, "speak: %d Hz with %d channel(s) is not something this can play\n", rate, channels);
		return 1;
	}
	if (volume < 0) {
		FILE *f = fopen("/data/bench/settings/speaker-volume", "r");

		volume = 60;
		if (f) {
			if (fscanf(f, "%d", &volume) != 1 || volume < 0)
				volume = 60;
			fclose(f);
		}
	}
	if (volume > 100)
		volume = 100;
	set_up_mixer(volume, gain);
	bus = open_bus(raw && in == 0 ? 'L' : 'F');
	if (bus >= 0) {
		out_rate = BUS_RATE;
		out_chunk = BUS_RATE / 50;	/* hand over 20 ms at a time */
	} else {
		pcm = open_playback(out_rate, 1);
		if (pcm < 0)
			pcm = open_playback(out_rate, 0);
		if (pcm < 0) {
			perror("speak: the sound device");
			return 1;
		}
	}
	step = ((unsigned long long)rate << 32) / out_rate;

	/* From a file, big reads. From stdin the sound may be live (somebody
	 * talking through the stream): take it 20 ms at a time, or it would be
	 * held back until a big read is full. */
	chunk = sizeof(buf) - sizeof(buf) % (2 * channels);
	if (in == 0 && 2 * channels * (rate / 50) < chunk)
		chunk = 2 * channels * (rate / 50);
	if (bus < 0)
		silence(300);		/* let the amplifier come up before the first sound */
	while ((n = read_full(in, buf, chunk)) > 0) {
		n /= 2 * channels;
		for (i = 0; i < n; i++) {
			int l = buf[i * channels], r = buf[i * channels + channels - 1];

			if (channels == 1)
				r = l;
			if (rate > out_rate) {
				/* to a lower rate: each frame out is the average of the
				 * frames in that fall into its time (which also keeps
				 * the pitches the lower rate cannot carry mostly out) */
				sum_l += l;
				sum_r += r;
				sum_n++;
				phase += 1ULL << 32;
				if (phase >= step) {
					put((int)(sum_l / sum_n), (int)(sum_r / sum_n));
					phase -= step;
					sum_l = sum_r = 0;
					sum_n = 0;
				}
				continue;
			}
			if (!have_prev) {
				pl = l;
				pr = r;
				have_prev = 1;
			}
			/* straight-line steps between the last frame and this one */
			while (phase < (1ULL << 32)) {
				long f = (long)(phase >> 16);	/* 0..65535 */

				put(pl + (int)(((long long)(l - pl) * f) >> 16), pr + (int)(((long long)(r - pr) * f) >> 16));
				phase += step;
			}
			phase -= 1ULL << 32;
			pl = l;
			pr = r;
		}
		frames_in += n;
	}
	if (bus >= 0) {
		char c;

		flush();
		/* wait until spkbus has played it all: it closes the connection then */
		shutdown(bus, SHUT_WR);
		alarm(20);
		while (read(bus, &c, 1) > 0)
			;
		close(bus);
	} else {
		silence(300);
		/* whole pages only: fill the last one with silence */
		while (out_n)
			put(0, 0);
		if (ioctl(pcm, SNDRV_PCM_IOCTL_DRAIN) < 0 && errno != EPIPE)
			perror("speak: drain");
		close(pcm);
	}
	fprintf(stderr, "speak: %lu frames at %d Hz in, %lu frames at %d Hz out%s, volume %d\n",
		frames_in, rate, frames_out, out_rate, bus >= 0 ? " through spkbus" : "", volume);
	return 0;
}
