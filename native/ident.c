/*
 * ident: what this unit calls itself on the network, taken from the address
 * Amazon gave it (the "mac_addr" entry of the identity store, the Wi-Fi
 * address, different on every unit).
 *
 *   ident name      cloudcam-xxxxxx   (the last six digits of that address)
 *   ident eth-mac   xx:xx:xx:xx:xx:xx an address for the Ethernet port
 *   ident id        xxxxxxxxxxxx      the address itself, twelve digits
 *
 * Why: the Ethernet port comes up with the bootloader's placeholder address
 * 00:11:22:33:44:55, the same on every unit, and under the one name
 * "cloudcam". Two cameras on one network would collide on both. The Ethernet
 * address is the unit's own with the "locally administered" bit turned over,
 * so it differs from the Wi-Fi address of the same unit (both may be on the
 * same network at once) and from every address a maker has been given.
 *
 * Prints one line and exits 0, or prints nothing, says why on stderr and
 * exits 1; the caller then keeps what it had. A second argument names the
 * store to read (for tests).
 *
 * The identity store: "beefdeed", 4 bytes version, 4 bytes count, then per
 * entry 16 bytes name, 3 x 4 bytes (size, exportable, permission), data.
 */
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define IDME_DEV "/dev/block/mmcblk0boot1"

static int hexval(int c)
{
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'a' && c <= 'f')
		return c - 'a' + 10;
	if (c >= 'A' && c <= 'F')
		return c - 'A' + 10;
	return -1;
}

/* The six bytes of "mac_addr" into mac; 0 when found and usable. */
static int read_mac(const char *path, unsigned char mac[6])
{
	static unsigned char buf[0x4000];
	int fd = open(path, O_RDONLY), got = 0, n, found = -1;
	unsigned int i, items, off = 16;

	if (fd < 0) {
		fprintf(stderr, "ident: cannot open the identity store\n");
		return -1;
	}
	while (got < (int)sizeof(buf) && (n = read(fd, buf + got, sizeof(buf) - got)) > 0)
		got += n;
	close(fd);
	if (got >= 16 && !memcmp(buf, "beefdeed", 8)) {
		items = buf[12] | buf[13] << 8 | buf[14] << 16 | (unsigned int)buf[15] << 24;
		for (i = 0; i < items && off + 28 <= (unsigned int)got; i++) {
			const unsigned char *e = buf + off;
			unsigned int size = e[16] | e[17] << 8 | e[18] << 16 | (unsigned int)e[19] << 24;

			if (size > (unsigned int)got - off - 28)
				break;
			if (!memcmp(e, "mac_addr", 9)) {
				int k, hi, lo;

				found = 0;
				if (size < 12 || (size > 12 && e[28 + 12]))
					found = -2;
				for (k = 0; k < 6 && !found; k++) {
					hi = hexval(e[28 + 2 * k]);
					lo = hexval(e[28 + 2 * k + 1]);
					if (hi < 0 || lo < 0)
						found = -2;
					else
						mac[k] = hi << 4 | lo;
				}
				break;
			}
			off += 28 + size;
		}
	}
	memset(buf, 0, sizeof(buf));
	if (found == -1) {
		fprintf(stderr, "ident: no address entry in the identity store\n");
		return -1;
	}
	if (found == -2) {
		fprintf(stderr, "ident: the address entry is not twelve hexadecimal digits\n");
		return -1;
	}
	/* Not an address a unit can have: all zero, all ones, or a group address. */
	if (!(mac[0] | mac[1] | mac[2] | mac[3] | mac[4] | mac[5]) ||
	    (mac[0] & mac[1] & mac[2] & mac[3] & mac[4] & mac[5]) == 0xff || (mac[0] & 1)) {
		fprintf(stderr, "ident: the address entry is not a unit's address\n");
		return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	unsigned char mac[6];

	if (argc < 2 || argc > 3 ||
	    (strcmp(argv[1], "name") && strcmp(argv[1], "eth-mac") && strcmp(argv[1], "id"))) {
		fprintf(stderr, "usage: ident name | eth-mac | id\n");
		return 1;
	}
	if (read_mac(argc == 3 ? argv[2] : IDME_DEV, mac))
		return 1;
	if (!strcmp(argv[1], "name"))
		printf("cloudcam-%02x%02x%02x\n", mac[3], mac[4], mac[5]);
	else if (!strcmp(argv[1], "eth-mac"))
		printf("%02x:%02x:%02x:%02x:%02x:%02x\n", mac[0] ^ 0x02, mac[1], mac[2], mac[3], mac[4], mac[5]);
	else
		printf("%02x%02x%02x%02x%02x%02x\n", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
	return 0;
}
