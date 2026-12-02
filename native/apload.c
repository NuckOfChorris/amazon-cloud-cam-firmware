/*
 * apload: loads a kernel module of ours on the Cloud Cam.
 *
 *   apload check                    is this the kernel we know? (changes nothing)
 *   apload <module file> [<parameters>]
 *
 * Why it exists. The camera has one radio and Amazon's driver for it
 * (mt_wifi.ko) can only JOIN a network: it has no access point code in it.
 * For set-up mode (native/setup-init.sh) the camera has to BE a network, and
 * that takes MediaTek's own access point driver, built by us for this
 * kernel (tools/apdriver). But Amazon's kernel is built to take only modules
 * signed with Amazon's key (CONFIG_MODULE_SIG_FORCE), and nobody else has
 * that key.
 *
 * What it does. Root can reach the kernel's memory through /dev/mem on this
 * processor. The kernel function that judges a module's signature,
 * mod_verify_sig, is made to answer "good" for the moment of loading: its
 * first two instructions are replaced by "return 0" (jr ra; move v0,zero),
 * the module is loaded, and the two instructions are put back. Nothing on
 * the storage changes and a restart undoes everything.
 *
 * What keeps it from doing harm:
 *   - The function's address is read from the running kernel
 *     (/proc/kallsyms), never assumed.
 *   - Nothing is written unless the two words there are exactly the ones
 *     this kernel build has (the function's own first two instructions). A
 *     different kernel is left alone.
 *   - The original words are put back whatever init_module answers, and
 *     read back.
 *   - The module file must end with the kernel's marker "~Module signature
 *     appended~\n" (the build adds it): without it the kernel does not call
 *     the function at all and refuses the file by itself.
 *
 * The kernel cannot unload modules (no CONFIG_MODULE_UNLOAD), so what is
 * loaded stays until the next restart. Root. Static, glibc.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#define SYMBOL "mod_verify_sig"
/* its first two instructions in Amazon's kernel 3.10.108 of 8 May 2019:
 * addiu sp,sp,-80 and sw ra,76(sp) */
#define WORD0 0x27bdffb0u
#define WORD1 0xafbf004cu
/* jr ra; move v0,zero (the second is in the delay slot) */
#define PATCH0 0x03e00008u
#define PATCH1 0x00001021u
#define MARKER "~Module signature appended~\n"
#define KPTR "/proc/sys/kernel/kptr_restrict"

static int read_small(const char *path, char *buf, size_t size)
{
	int fd = open(path, O_RDONLY);
	ssize_t n;

	if (fd < 0)
		return -1;
	n = read(fd, buf, size - 1);
	close(fd);
	if (n < 0)
		return -1;
	buf[n] = 0;
	return 0;
}

static int write_small(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY);
	int ok;

	if (fd < 0)
		return -1;
	ok = write(fd, text, strlen(text)) == (ssize_t)strlen(text);
	close(fd);
	return ok ? 0 : -1;
}

/* The kernel hides addresses from everybody while kptr_restrict is 2; with
 * 1, root sees them. It is put back as it was. */
static unsigned long find_symbol(void)
{
	char was[8] = "", line[256];
	unsigned long addr = 0;
	FILE *f;

	if (read_small(KPTR, was, sizeof(was)) < 0)
		return 0;
	if (write_small(KPTR, "1\n") < 0)
		return 0;
	f = fopen("/proc/kallsyms", "r");
	while (f && fgets(line, sizeof(line), f)) {
		unsigned long a;
		char type, name[128];

		if (sscanf(line, "%lx %c %127s", &a, &type, name) == 3 && !strcmp(name, SYMBOL)) {
			addr = a;
			break;
		}
	}
	if (f)
		fclose(f);
	write_small(KPTR, was);
	return addr;
}

int main(int argc, char **argv)
{
	unsigned long addr, phys, page;
	volatile unsigned int *map, *w;
	int check = argc == 2 && !strcmp(argv[1], "check");
	int fd, mem, result = 0, saved_errno = 0;
	struct stat st;
	char *image = NULL;

	if (argc < 2 || argc > 3 || (check && argc != 2)) {
		fprintf(stderr, "usage: apload check | apload <module file> [<parameters>]\n");
		return 2;
	}
	addr = find_symbol();
	/* kernel code lives in the directly mapped segment: 0x80000000 on */
	if (addr < 0x80000000ul || addr >= 0x88000000ul || (addr & 3) || (addr & 0xfff) > 0xff8) {
		fprintf(stderr, "apload: no usable address for %s (%lx)\n", SYMBOL, addr);
		return 1;
	}
	phys = addr - 0x80000000ul;
	page = phys & ~0xffful;
	mem = open("/dev/mem", (check ? O_RDONLY : O_RDWR) | O_SYNC);
	if (mem < 0) {
		fprintf(stderr, "apload: /dev/mem: %s\n", strerror(errno));
		return 1;
	}
	map = mmap(NULL, 0x1000, check ? PROT_READ : PROT_READ | PROT_WRITE, MAP_SHARED, mem, page);
	if (map == MAP_FAILED) {
		fprintf(stderr, "apload: mapping kernel memory: %s\n", strerror(errno));
		return 1;
	}
	w = map + (phys - page) / 4;
	if (w[0] != WORD0 || w[1] != WORD1) {
		fprintf(stderr, "apload: this is not the kernel this program knows (%08x %08x): nothing done\n", w[0], w[1]);
		return 1;
	}
	if (check) {
		printf("the kernel is the one this program knows\n");
		return 0;
	}

	fd = open(argv[1], O_RDONLY | O_NOFOLLOW);
	if (fd < 0 || fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size < (off_t)sizeof(MARKER) ||
	    st.st_size > 16 * 1024 * 1024) {
		fprintf(stderr, "apload: %s: not a usable file\n", argv[1]);
		return 1;
	}
	image = malloc(st.st_size);
	if (!image || read(fd, image, st.st_size) != st.st_size) {
		fprintf(stderr, "apload: %s: could not be read\n", argv[1]);
		return 1;
	}
	close(fd);
	if (memcmp(image + st.st_size - (sizeof(MARKER) - 1), MARKER, sizeof(MARKER) - 1)) {
		fprintf(stderr, "apload: %s does not end with the kernel's marker\n", argv[1]);
		return 1;
	}

	/* the delay slot first: a function that is "jr ra" with its old second
	 * instruction would still run to a wrong end */
	w[1] = PATCH1;
	w[0] = PATCH0;
	if (syscall(SYS_init_module, image, (unsigned long)st.st_size, argc == 3 ? argv[2] : "") < 0) {
		result = 1;
		saved_errno = errno;
	}
	w[0] = WORD0;
	w[1] = WORD1;
	if (w[0] != WORD0 || w[1] != WORD1) {
		fprintf(stderr, "apload: THE KERNEL'S CHECK COULD NOT BE PUT BACK (%08x %08x); a restart does it\n", w[0], w[1]);
		result = 3;
	}
	if (result == 1)
		fprintf(stderr, "apload: the kernel did not take %s: %s\n", argv[1], strerror(saved_errno));
	else if (result == 0)
		printf("loaded %s\n", argv[1]);
	return result;
}
