/*
 * mixer: list or set the controls of a sound card on the camera (there is no
 * amixer or tinymix in Amazon's firmware).
 *
 *   mixer <card>                      list every control with its values
 *   mixer <card> <numid> <value>...   set a control (one value per channel)
 *
 * Card 1 is the video chip's USB audio (the microphone); it only exists
 * while the video pipeline has the chip running. Card 0 is the speaker.
 *
 * Static, glibc, plain ALSA control ioctls. Build: native/build.sh.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <sound/asound.h>

int main(int argc, char **argv)
{
	struct snd_ctl_elem_list list;
	struct snd_ctl_elem_id *ids;
	char path[40];
	unsigned int i, j;
	int fd;

	if (argc < 2) {
		fprintf(stderr, "usage: mixer <card> [<numid> <value>...]\n");
		return 2;
	}
	snprintf(path, sizeof(path), "/dev/snd/controlC%d", atoi(argv[1]));
	fd = open(path, O_RDWR);
	if (fd < 0) {
		perror(path);
		return 1;
	}
	if (argc >= 4) {
		struct snd_ctl_elem_info info;
		struct snd_ctl_elem_value val;

		memset(&info, 0, sizeof(info));
		info.id.numid = atoi(argv[2]);
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &info) < 0) {
			perror("no such control");
			return 1;
		}
		memset(&val, 0, sizeof(val));
		val.id.numid = info.id.numid;
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_READ, &val) < 0) {
			perror("read");
			return 1;
		}
		for (j = 0; j < info.count && (int)j < argc - 3; j++) {
			if (info.type == SNDRV_CTL_ELEM_TYPE_ENUMERATED)
				val.value.enumerated.item[j] = atoi(argv[3 + j]);
			else
				val.value.integer.value[j] = atol(argv[3 + j]);
		}
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_WRITE, &val) < 0) {
			perror("write");
			return 1;
		}
	}
	memset(&list, 0, sizeof(list));
	if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0) {
		perror("list");
		return 1;
	}
	ids = calloc(list.count ? list.count : 1, sizeof(*ids));
	list.space = list.count;
	list.pids = ids;
	if (!ids || ioctl(fd, SNDRV_CTL_IOCTL_ELEM_LIST, &list) < 0) {
		perror("list");
		return 1;
	}
	for (i = 0; i < list.used; i++) {
		struct snd_ctl_elem_info info;
		struct snd_ctl_elem_value val;

		memset(&info, 0, sizeof(info));
		info.id = ids[i];
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_INFO, &info) < 0)
			continue;
		memset(&val, 0, sizeof(val));
		val.id = ids[i];
		printf("%3u  %-36s", info.id.numid, (const char *)info.id.name);
		if (ioctl(fd, SNDRV_CTL_IOCTL_ELEM_READ, &val) < 0) {
			printf(" (cannot read)\n");
			continue;
		}
		for (j = 0; j < info.count && j < 8; j++) {
			if (info.type == SNDRV_CTL_ELEM_TYPE_BOOLEAN)
				printf(" %s", val.value.integer.value[j] ? "on" : "off");
			else if (info.type == SNDRV_CTL_ELEM_TYPE_INTEGER)
				printf(" %ld", val.value.integer.value[j]);
			else if (info.type == SNDRV_CTL_ELEM_TYPE_ENUMERATED)
				printf(" item %u", val.value.enumerated.item[j]);
			else
				printf(" ?");
		}
		if (info.type == SNDRV_CTL_ELEM_TYPE_INTEGER)
			printf("   (range %ld to %ld)", info.value.integer.min, info.value.integer.max);
		printf("\n");
	}
	return 0;
}
