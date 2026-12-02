/*
 * multi: all our static programs in one file, each under its own name.
 *
 *   /bench/speakd ...          (a link to this file: runs speakd)
 *   multi speakd ...           (the same, by hand)
 *
 * Why. Each of our programs is linked statically, so each carried its own
 * copy of the C library: fifteen programs, fifteen copies, about 650 kB a
 * time. The camera's kernel unpacks its ramdisk with gzip only, and gzip
 * looks back 32 kB: it cannot see that the copies are the same. By release
 * 1.6 the image was 12.22 MB of the 12 MB (12.58 million bytes) that the
 * bootloader and the updater take. Linked together the programs share one
 * copy, and the image is about a third smaller.
 *
 * How. No program's source is changed. native/build.sh compiles each one as
 * before, joins its object files into one (ld -r), renames its main() to
 * <name>_main and puts the program's name in front of every other name it
 * defines (objcopy), so that two programs with a function of the same name
 * do not meet. This file
 * is the one main(): it looks at the name it was called by and runs that
 * program. In the image the programs are links to /bench/multi
 * (tools/make_bootimg.py).
 *
 * The list below is made by build.sh (multi-list.h), so that it cannot
 * differ from what was linked in.
 */
#include <stdio.h>
#include <string.h>

#define PROGRAM(name) int name##_main(int argc, char **argv);
#include "multi-list.h"
#undef PROGRAM

static const struct {
	const char *name;
	int (*run)(int argc, char **argv);
} programs[] = {
#define PROGRAM(name) { #name, name##_main },
#include "multi-list.h"
#undef PROGRAM
};

int main(int argc, char **argv)
{
	const char *name = argc > 0 && argv[0] ? argv[0] : "";
	const char *slash = strrchr(name, '/');
	size_t i, n = sizeof(programs) / sizeof(programs[0]);

	if (slash)
		name = slash + 1;
	for (i = 0; i < n; i++)
		if (!strcmp(name, programs[i].name))
			return programs[i].run(argc, argv);
	if (argc > 1)
		for (i = 0; i < n; i++)
			if (!strcmp(argv[1], programs[i].name))
				return programs[i].run(argc - 1, argv + 1);
	fprintf(stderr, "multi: call me by a program's name, or as: multi <program> [arguments]. Programs:");
	for (i = 0; i < n; i++)
		fprintf(stderr, " %s", programs[i].name);
	fprintf(stderr, "\n");
	return 127;
}
