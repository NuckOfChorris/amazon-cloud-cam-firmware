/*
 * mempeek: read 32-bit registers of the processor through /dev/mem. A bench
 * tool; it is in no image.
 *
 *   mempeek <physical address, hex> [<count>]
 *   mempeek <physical address, hex> = <value, hex>       write one register
 *
 * Reading is what it is for (pin functions, GPIO directions and levels).
 * The write is there for one purpose, finding which pin a light hangs on:
 * a wrong write to this processor's registers can stop the camera, so every
 * use is written down first and nothing is written that a restart does not
 * undo. Static, glibc.
 */
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	unsigned long addr, base, value = 0;
	int count = 1, i, fd, writing = 0;
	volatile unsigned int *map;

	if (argc == 4 && !strcmp(argv[2], "=")) {
		writing = 1;
		value = strtoul(argv[3], NULL, 16);
	} else if (argc == 3) {
		count = atoi(argv[2]);
	} else if (argc != 2) {
		fprintf(stderr, "usage: mempeek <address, hex> [<count>] | mempeek <address, hex> = <value, hex>\n");
		return 1;
	}
	addr = strtoul(argv[1], NULL, 16);
	if ((addr & 3) || count < 1 || count > 64 || (addr & 0xfff) + 4ul * count > 0x1000) {
		fprintf(stderr, "mempeek: a multiple of four, at most 64 registers, within one page\n");
		return 1;
	}
	fd = open("/dev/mem", (writing ? O_RDWR : O_RDONLY) | O_SYNC);
	if (fd < 0) {
		perror("mempeek: /dev/mem");
		return 1;
	}
	base = addr & ~0xffful;
	map = mmap(NULL, 0x1000, writing ? PROT_READ | PROT_WRITE : PROT_READ, MAP_SHARED, fd, base);
	if (map == MAP_FAILED) {
		perror("mempeek: mmap");
		return 1;
	}
	if (writing) {
		printf("%08lx: %08x -> ", addr, map[(addr - base) / 4]);
		map[(addr - base) / 4] = (unsigned int)value;
		printf("%08x\n", map[(addr - base) / 4]);
		return 0;
	}
	for (i = 0; i < count; i++)
		printf("%08lx: %08x\n", addr + 4ul * i, map[(addr - base) / 4 + i]);
	return 0;
}
