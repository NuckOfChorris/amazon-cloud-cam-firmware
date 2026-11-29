/*
 * sound.h: what speak and spkbus both do with the kernel's sound interface
 * for the speaker (card 0: the main processor's I2S output into the
 * TLV320DAC3100 amplifier chip). No ALSA library: plain ioctls on
 * /dev/snd/controlC0 and /dev/snd/pcmC0D0p, which belong to group "audio".
 *
 * Everything is static: include it once in each program.
 */
#ifndef BENCH_SOUND_H
#define BENCH_SOUND_H

#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <sound/asound.h>

#define PERIOD 768		/* frames; the driver's fixed 3072-byte page */
#define PERIODS 8

/* Sets a mixer control by its name (all its channels to the one value). */
static int set_control(int fd, const char *name, long value)
{
	struct snd_ctl_elem_list list;
	struct snd_ctl_elem_id ids[32];
	unsigned int i;

	memset(&list, 0, sizeof(list));
	list.space = 32;
	list.pids = ids;
	if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0)
		return -1;
	for (i = 0; i < list.used && i < 32; i++) {
		struct snd_ctl_elem_info info;
		struct snd_ctl_elem_value val;
		unsigned int j;

		if (strcmp((const char *)ids[i].name, name))
			continue;
		memset(&info, 0, sizeof(info));
		info.id = ids[i];
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &info) < 0)
			return -1;
		memset(&val, 0, sizeof(val));
		val.id = ids[i];
		for (j = 0; j < info.count && j < 2; j++)
			val.value.integer.value[j] = value;
		return ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, &val) < 0 ? -1 : 0;
	}
	errno = ENOENT;
	return -1;
}

static void set_interval(struct snd_pcm_hw_params *p, int which, unsigned int value)
{
	struct snd_interval *i = &p->intervals[which - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL];

	i->min = i->max = value;
	i->integer = 1;
}

static void set_mask(struct snd_pcm_hw_params *p, int which, unsigned int bit)
{
	struct snd_mask *m = &p->masks[which - SNDRV_PCM_HW_PARAM_FIRST_MASK];

	memset(m, 0, sizeof(*m));
	m->bits[bit >> 5] = 1u << (bit & 31);
}

/* Opens the speaker's device for 16-bit samples, two channels (the only
 * count it takes), at the given rate, and makes it ready. */
__attribute__((unused)) static int open_playback(int rate, int fixed_buffer)
{
	struct snd_pcm_hw_params p;
	int i, fd = open("/dev/snd/pcmC0D0p", O_RDWR);

	if (fd < 0)
		return -1;
	memset(&p, 0, sizeof(p));
	for (i = 0; i <= SNDRV_PCM_HW_PARAM_LAST_MASK - SNDRV_PCM_HW_PARAM_FIRST_MASK; i++)
		memset(p.masks[i].bits, 0xff, sizeof(p.masks[i].bits));
	for (i = 0; i <= SNDRV_PCM_HW_PARAM_LAST_INTERVAL - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL; i++) {
		p.intervals[i].min = 0;
		p.intervals[i].max = ~0u;
	}
	p.rmask = ~0u;
	p.info = ~0u;
	set_mask(&p, SNDRV_PCM_HW_PARAM_ACCESS, SNDRV_PCM_ACCESS_RW_INTERLEAVED);
	set_mask(&p, SNDRV_PCM_HW_PARAM_FORMAT, SNDRV_PCM_FORMAT_S16_LE);
	set_mask(&p, SNDRV_PCM_HW_PARAM_SUBFORMAT, SNDRV_PCM_SUBFORMAT_STD);
	set_interval(&p, SNDRV_PCM_HW_PARAM_CHANNELS, 2);
	set_interval(&p, SNDRV_PCM_HW_PARAM_RATE, rate);
	if (fixed_buffer) {
		set_interval(&p, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, PERIOD);
		set_interval(&p, SNDRV_PCM_HW_PARAM_PERIODS, PERIODS);
	}
	if (ioctl(fd, SNDRV_PCM_IOCTL_HW_PARAMS, &p) < 0 || ioctl(fd, SNDRV_PCM_IOCTL_PREPARE) < 0) {
		int e = errno;

		close(fd);
		errno = e;
		return -1;
	}
	return fd;
}

/* Where spkbus listens, and the form of the sound it takes: 16-bit samples,
 * one channel, at BUS_RATE, after one letter: 'F' for a file (all of it is
 * played, the sender is held back to playing speed) or 'L' for live sound
 * (kept close to the present; what arrives too late is dropped). */
#define BUS_SOCKET "/tmp/spkbus.sock"
#define BUS_RATE 16000

#endif
