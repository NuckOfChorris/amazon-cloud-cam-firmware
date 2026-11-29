/*
 * v4l2cap: look at a V4L2 capture device and optionally save frames.
 *
 *   v4l2cap <device>                          capabilities, formats, sizes
 *   v4l2cap <device> <frames> <out file> [fourcc [width height]]
 *
 * Frames are written one after another exactly as the driver hands them over.
 * Static, glibc. Build: native/build.sh.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <unistd.h>
#include <linux/videodev2.h>

/* The 3.10 kernel's layout (32-bit timeval). A 64-bit time_t build gets ENOTTY. */
_Static_assert(sizeof(struct v4l2_buffer) == 68, "build with 32-bit time_t");

static const char *fcc(unsigned int f, char *b)
{
	int i;

	for (i = 0; i < 4; i++) {
		unsigned char c = (f >> (8 * i)) & 0xff;
		b[i] = (c >= 32 && c < 127) ? c : '?';
	}
	b[4] = 0;
	return b;
}

int main(int argc, char **argv)
{
	struct v4l2_capability cap;
	struct v4l2_format fmt;
	struct v4l2_requestbuffers req;
	struct v4l2_streamparm parm;
	char b[5];
	void *maps[8];
	size_t lens[8];
	int fd, i, n, type = V4L2_BUF_TYPE_VIDEO_CAPTURE;
	unsigned int total = 0;
	FILE *out;

	if (argc < 2) {
		fprintf(stderr, "usage: v4l2cap <device> [frames out [fourcc [w h]]]\n");
		return 2;
	}
	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		perror(argv[1]);
		return 1;
	}
	memset(&cap, 0, sizeof(cap));
	if (ioctl(fd, VIDIOC_QUERYCAP, &cap) < 0) {
		perror("VIDIOC_QUERYCAP");
		return 1;
	}
	printf("driver %s, card %s, bus %s, caps 0x%08x\n", cap.driver, cap.card,
	       cap.bus_info, cap.capabilities);
	for (i = 0;; i++) {
		struct v4l2_fmtdesc d;
		int j;

		memset(&d, 0, sizeof(d));
		d.index = i;
		d.type = type;
		if (ioctl(fd, VIDIOC_ENUM_FMT, &d) < 0)
			break;
		printf("format %d: %s 0x%08x \"%s\" flags 0x%x\n", i, fcc(d.pixelformat, b),
		       d.pixelformat, d.description, d.flags);
		for (j = 0; j < 12; j++) {
			struct v4l2_frmsizeenum s;

			memset(&s, 0, sizeof(s));
			s.index = j;
			s.pixel_format = d.pixelformat;
			if (ioctl(fd, VIDIOC_ENUM_FRAMESIZES, &s) < 0)
				break;
			if (s.type == V4L2_FRMSIZE_TYPE_DISCRETE)
				printf("    %ux%u\n", s.discrete.width, s.discrete.height);
			else
				printf("    %ux%u to %ux%u step %ux%u\n", s.stepwise.min_width,
				       s.stepwise.min_height, s.stepwise.max_width,
				       s.stepwise.max_height, s.stepwise.step_width,
				       s.stepwise.step_height);
		}
	}
	memset(&fmt, 0, sizeof(fmt));
	fmt.type = type;
	if (ioctl(fd, VIDIOC_G_FMT, &fmt) == 0)
		printf("current: %s %ux%u, sizeimage %u, field %u\n",
		       fcc(fmt.fmt.pix.pixelformat, b), fmt.fmt.pix.width, fmt.fmt.pix.height,
		       fmt.fmt.pix.sizeimage, fmt.fmt.pix.field);
	memset(&parm, 0, sizeof(parm));
	parm.type = type;
	if (ioctl(fd, VIDIOC_G_PARM, &parm) == 0)
		printf("frame interval %u/%u\n", parm.parm.capture.timeperframe.numerator,
		       parm.parm.capture.timeperframe.denominator);
	if (argc < 4)
		return 0;

	n = atoi(argv[2]);
	out = fopen(argv[3], "wb");
	if (!out) {
		perror(argv[3]);
		return 1;
	}
	if (argc > 4 && strlen(argv[4]) == 4)
		fmt.fmt.pix.pixelformat = v4l2_fourcc(argv[4][0], argv[4][1], argv[4][2], argv[4][3]);
	if (argc > 6) {
		fmt.fmt.pix.width = atoi(argv[5]);
		fmt.fmt.pix.height = atoi(argv[6]);
	}
	if (ioctl(fd, VIDIOC_S_FMT, &fmt) < 0) {
		perror("VIDIOC_S_FMT");
		return 1;
	}
	printf("set: %s %ux%u, sizeimage %u\n", fcc(fmt.fmt.pix.pixelformat, b),
	       fmt.fmt.pix.width, fmt.fmt.pix.height, fmt.fmt.pix.sizeimage);
	memset(&req, 0, sizeof(req));
	req.count = 6;
	req.type = type;
	req.memory = V4L2_MEMORY_MMAP;
	if (ioctl(fd, VIDIOC_REQBUFS, &req) < 0) {
		perror("VIDIOC_REQBUFS");
		return 1;
	}
	if (req.count > 8)
		req.count = 8;
	for (i = 0; i < (int)req.count; i++) {
		struct v4l2_buffer buf;

		memset(&buf, 0, sizeof(buf));
		buf.type = type;
		buf.memory = V4L2_MEMORY_MMAP;
		buf.index = i;
		if (ioctl(fd, VIDIOC_QUERYBUF, &buf) < 0) {
			perror("VIDIOC_QUERYBUF");
			return 1;
		}
		lens[i] = buf.length;
		maps[i] = mmap(NULL, buf.length, PROT_READ | PROT_WRITE, MAP_SHARED, fd, buf.m.offset);
		if (maps[i] == MAP_FAILED) {
			perror("mmap");
			return 1;
		}
		if (ioctl(fd, VIDIOC_QBUF, &buf) < 0) {
			perror("VIDIOC_QBUF");
			return 1;
		}
	}
	if (ioctl(fd, VIDIOC_STREAMON, &type) < 0) {
		perror("VIDIOC_STREAMON");
		return 1;
	}
	printf("streaming, %u buffers of %lu bytes\n", req.count, (unsigned long)lens[0]);
	for (i = 0; i < n; i++) {
		struct v4l2_buffer buf;
		struct timeval tv = { 5, 0 };
		fd_set fds;

		FD_ZERO(&fds);
		FD_SET(fd, &fds);
		if (select(fd + 1, &fds, NULL, NULL, &tv) <= 0) {
			printf("no frame within 5 s (after %d frames)\n", i);
			break;
		}
		memset(&buf, 0, sizeof(buf));
		buf.type = type;
		buf.memory = V4L2_MEMORY_MMAP;
		if (ioctl(fd, VIDIOC_DQBUF, &buf) < 0) {
			perror("VIDIOC_DQBUF");
			break;
		}
		if (i < 8 || i == n - 1) {
			unsigned char *p = maps[buf.index];

			printf("frame %d: %u bytes, flags 0x%x, first bytes "
			       "%02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x\n",
			       i, buf.bytesused, buf.flags, p[0], p[1], p[2], p[3], p[4], p[5],
			       p[6], p[7], p[8], p[9], p[10], p[11]);
		}
		fwrite(maps[buf.index], 1, buf.bytesused, out);
		total += buf.bytesused;
		if (ioctl(fd, VIDIOC_QBUF, &buf) < 0) {
			perror("VIDIOC_QBUF");
			break;
		}
	}
	ioctl(fd, VIDIOC_STREAMOFF, &type);
	fclose(out);
	printf("%d frames, %u bytes written to %s\n", i, total, argv[3]);
	return 0;
}
