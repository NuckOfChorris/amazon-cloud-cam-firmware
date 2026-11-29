/*
 * geoboot: ask Amazon's own library on the camera to start the GEO GC6500
 * video chip (reset pulse, firmware over USB, configuration), then leave.
 *
 * The chip keeps running after this program exits; it re-appears on USB as a
 * UVC camera and the kernel creates /dev/video0.
 *
 * This is linked against the camera's own C library (bionic) and
 * /system/lib/libgc6500util.so, not against glibc, so it has its own tiny
 * start-up code instead of the toolchain's. Build: native/build.sh.
 *
 * What is known of the library's interface comes from its export table and
 * the first instructions of each function: gc6500_device_acquire() takes no
 * argument and calls gc6500_device_acquire_mode(3).
 *
 *   geoboot sensor 1|0
 *
 * calls gc6500_sensor_enable(context, 1 or 0) on the running chip. By its
 * code that sets the chip's own pin 5 (up to five tries). Amazon's video
 * service calls it when it leaves or enters "privacy mode"; with the pin
 * off the picture stops (found 29 Nov 2026: it is the picture's privacy
 * switch, not the microphone's). The context comes from
 * gc6500_create_context(), which takes no argument.
 *
 *   geoboot speaker 1|0      gc6500_speaker_enable(context, 1 or 0)
 *   geoboot aec 1|0          gc6500_aec_enable(context, 1 or 0)
 *
 * The chip's configuration starts with the speaker state "off".
 *
 *   geoboot ir               prints gc6500_get_ir_led_power(context, &value)
 *   geoboot ir <0-100>       gc6500_set_ir_led_power(context, value)
 *
 * The infrared LEDs hang on a PWM output of the video chip; by the library's
 * code the value is a percentage, 0 switches the output off, and more than
 * 100 is refused. Amazon's night vision element sets 50 whenever it goes to
 * night.
 */

/* from the camera's libc.so */
int printf(const char *fmt, ...);
int usleep(unsigned int usec);
int strcmp(const char *a, const char *b);
void exit(int status) __attribute__((noreturn));

/* from /system/lib/libgc6500util.so */
int gc6500_device_acquire(void);
int gc6500_device_acquire_mode(int mode);
int gc6500_device_release(void);
void *gc6500_create_context(void);
int gc6500_destroy_context(void *context);
int gc6500_sensor_enable(void *context, int enable);
int gc6500_speaker_enable(void *context, int enable);
int gc6500_aec_enable(void *context, int enable);
int gc6500_set_ir_led_power(void *context, unsigned int percent);
int gc6500_get_ir_led_power(void *context, unsigned int *percent);
int atoi(const char *s);

int main(int argc, char **argv, char **envp)
{
	int mode = 3, r;

	(void)envp;
	if (argc > 1 && !strcmp(argv[1], "release")) {
		r = gc6500_device_release();
		printf("geoboot: gc6500_device_release() returned %d\n", r);
		return r ? 1 : 0;
	}
	if (argc > 1 && !strcmp(argv[1], "ir")) {
		void *context = gc6500_create_context();
		unsigned int value = 12345;

		if (!context) {
			printf("geoboot: no context (is the chip running?)\n");
			return 1;
		}
		if (argc > 2) {
			value = atoi(argv[2]);
			r = gc6500_set_ir_led_power(context, value);
			printf("geoboot: gc6500_set_ir_led_power(%u) returned %d\n", value, r);
		} else {
			r = gc6500_get_ir_led_power(context, &value);
			printf("geoboot: gc6500_get_ir_led_power returned %d, value %u\n", r, value);
		}
		gc6500_destroy_context(context);
		return r ? 1 : 0;
	}
	if (argc > 2 && (!strcmp(argv[1], "sensor") || !strcmp(argv[1], "speaker") || !strcmp(argv[1], "aec"))) {
		void *context = gc6500_create_context();
		int on = argv[2][0] != '0';

		if (!context) {
			printf("geoboot: no context (is the chip running?)\n");
			return 1;
		}
		if (argv[1][1] == 'e')
			r = gc6500_sensor_enable(context, on);
		else if (argv[1][1] == 'p')
			r = gc6500_speaker_enable(context, on);
		else
			r = gc6500_aec_enable(context, on);
		printf("geoboot: gc6500_%s_enable(%d) returned %d\n", argv[1], on, r);
		gc6500_destroy_context(context);
		return r ? 1 : 0;
	}
	if (argc > 1)
		mode = argv[1][0] - '0';
	printf("geoboot: calling gc6500_device_acquire_mode(%d)\n", mode);
	r = gc6500_device_acquire_mode(mode);
	printf("geoboot: returned %d\n", r);
	usleep(500000);
	return r ? 1 : 0;
}

#include "bionic_crt.h"
