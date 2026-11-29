/*
 * i2cpeek: read registers of a chip on the camera's I2C bus. Reads only.
 *
 *   i2cpeek <bus> <chip address, hex> <first register, hex> [<count>]
 *
 * For chips whose registers are read by sending the register number and
 * then reading (the LP5562 light driver at 0x30 is one). It sets no page
 * and writes no register. Uses I2C_SLAVE_FORCE because the kernel's own
 * driver holds the address. Static, glibc.
 */
#include <fcntl.h>
#include <linux/i2c-dev.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	char dev[32];
	int fd, addr, first, count, i;

	if (argc < 4 || argc > 5) {
		fprintf(stderr, "usage: i2cpeek <bus> <chip address, hex> <first register, hex> [<count>]\n");
		return 1;
	}
	snprintf(dev, sizeof(dev), "/dev/i2c-%d", atoi(argv[1]));
	addr = (int)strtol(argv[2], NULL, 16);
	first = (int)strtol(argv[3], NULL, 16);
	count = argc == 5 ? atoi(argv[4]) : 1;
	if (addr < 3 || addr > 0x77 || first < 0 || first > 255 || count < 1 || first + count > 256) {
		fprintf(stderr, "i2cpeek: address 03 to 77, registers 00 to ff\n");
		return 1;
	}
	fd = open(dev, O_RDWR);
	if (fd < 0 || ioctl(fd, I2C_SLAVE_FORCE, addr) < 0) {
		perror("i2cpeek");
		return 1;
	}
	for (i = 0; i < count; i++) {
		unsigned char reg = first + i, value;

		if (write(fd, &reg, 1) != 1 || read(fd, &value, 1) != 1) {
			printf("%02x: no answer\n", reg);
			continue;
		}
		printf("%02x: %02x\n", reg, value);
	}
	close(fd);
	return 0;
}
