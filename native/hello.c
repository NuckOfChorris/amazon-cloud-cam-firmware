/* First program of our own for the camera: proves the toolchain and the
 * kernel agree. Build (on the Pi): mipsel-linux-gnu-gcc -static -Os -o hello hello.c */
#include <stdio.h>
#include <sys/utsname.h>

int main(void)
{
	struct utsname u;
	volatile double x = 1.5;

	uname(&u);
	printf("hello from a static mipsel program on %s %s (%s); 1.5 * 2 = %.1f\n",
	       u.sysname, u.release, u.machine, x * 2);
	return 0;
}
