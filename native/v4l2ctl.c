/*
 * v4l2ctl: list a V4L2 device's controls, read one, set one. A bench tool
 * (there is no v4l2-ctl on the camera).
 *
 *   v4l2ctl <device>                       lists every control: id, name, range, value
 *   v4l2ctl <device> <id, hex>             prints that control's value
 *   v4l2ctl <device> <id, hex> <value>     sets it
 *
 * The video chip shows itself to Linux as a USB camera (UVC), and the
 * kernel's driver turns the chip's picture settings into V4L2 controls.
 * Static, glibc.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	struct v4l2_queryctrl q;
	struct v4l2_control c;
	int fd;

	if (argc < 2 || argc > 4) {
		fprintf(stderr, "usage: v4l2ctl <device> [<id, hex> [<value>]]\n");
		return 1;
	}
	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		perror(argv[1]);
		return 1;
	}
	if (argc == 2) {
		memset(&q, 0, sizeof(q));
		q.id = V4L2_CTRL_FLAG_NEXT_CTRL;
		while (ioctl(fd, VIDIOC_QUERYCTRL, &q) == 0) {
			memset(&c, 0, sizeof(c));
			c.id = q.id;
			if (q.flags & V4L2_CTRL_FLAG_DISABLED)
				printf("%08x  %-32s disabled\n", q.id, q.name);
			else if (ioctl(fd, VIDIOC_G_CTRL, &c) == 0)
				printf("%08x  %-32s %d to %d step %d default %d  now %d%s\n", q.id, q.name, q.minimum, q.maximum,
				       q.step, q.default_value, c.value, q.flags & V4L2_CTRL_FLAG_READ_ONLY ? "  (read only)" : "");
			else
				printf("%08x  %-32s %d to %d step %d default %d  (not readable: %s)\n", q.id, q.name, q.minimum,
				       q.maximum, q.step, q.default_value, strerror(errno));
			q.id |= V4L2_CTRL_FLAG_NEXT_CTRL;
		}
		return 0;
	}
	memset(&c, 0, sizeof(c));
	c.id = strtoul(argv[2], NULL, 16);
	if (argc == 4) {
		c.value = atoi(argv[3]);
		if (ioctl(fd, VIDIOC_S_CTRL, &c) < 0) {
			perror("set");
			return 1;
		}
	}
	if (ioctl(fd, VIDIOC_G_CTRL, &c) < 0) {
		perror("get");
		return 1;
	}
	printf("%08x = %d\n", c.id, c.value);
	return 0;
}
