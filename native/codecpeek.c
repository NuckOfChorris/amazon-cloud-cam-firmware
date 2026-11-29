/*
 * codecpeek: read registers of the TLV320DAC3100 audio chip straight from the
 * chip (I2C bus 0, address 0x18), past the kernel driver's cache.
 *
 *   codecpeek <page> <first register> [count]
 *   codecpeek <page> <register> = <value>      (write one register)
 *
 * The chip's registers are in pages chosen by register 0. This reads the
 * page in force, selects the wanted page, reads, and puts the first page
 * back, so the kernel driver (which keeps its own idea of the page) is left
 * as it was. The write form changes a register behind the driver's back:
 * the driver's own copy of the register does not follow, and the driver may
 * write it again at any time. For experiments only.
 *
 * Static, glibc. Build: native/build.sh.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <linux/i2c-dev.h>

static int rd(int fd, unsigned char reg)
{
	unsigned char v;

	if (write(fd, &reg, 1) != 1 || read(fd, &v, 1) != 1)
		return -1;
	return v;
}

static int wr(int fd, unsigned char reg, unsigned char val)
{
	unsigned char b[2] = { reg, val };

	return write(fd, b, 2) == 2 ? 0 : -1;
}

int main(int argc, char **argv)
{
	int fd, page, first, count, was, i;

	if (argc < 3) {
		fprintf(stderr, "usage: codecpeek <page> <first register> [count]\n");
		return 2;
	}
	page = atoi(argv[1]);
	first = atoi(argv[2]);
	count = argc > 3 ? atoi(argv[3]) : 1;
	if (argc > 4 && argv[3][0] == '=')
		count = 1;
	fd = open("/dev/i2c-0", O_RDWR);
	if (fd < 0 || ioctl(fd, I2C_SLAVE_FORCE, 0x18) < 0) {
		perror("/dev/i2c-0, address 0x18");
		return 1;
	}
	was = rd(fd, 0);
	if (was < 0) {
		perror("the chip does not answer");
		return 1;
	}
	if (was != page && wr(fd, 0, page) < 0) {
		perror("page select");
		return 1;
	}
	if (argc > 4 && argv[3][0] == '=') {
		int before = rd(fd, first);

		if (wr(fd, first, strtol(argv[4], NULL, 0)) < 0)
			perror("write");
		printf("page %d register %d was 0x%02x, written 0x%02lx\n", page, first, before,
		       strtol(argv[4], NULL, 0));
	}
	for (i = 0; i < count; i++)
		printf("page %d register %d: 0x%02x\n", page, first + i, rd(fd, first + i));
	if (was != page && wr(fd, 0, was) < 0)
		fprintf(stderr, "WARNING: could not put page %d back\n", was);
	printf("(page in force before and after: %d)\n", was);
	return 0;
}
