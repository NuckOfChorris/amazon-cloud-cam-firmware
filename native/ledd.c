/*
 * ledd: the light on the front of the camera says something true.
 *
 *   ledd <state file> <settings dir> [<leds dir> [<pattern file> [<keyd's dir>]]]
 *
 * What the light shows:
 *
 *   off                 the camera is running and nobody is taking the stream
 *   steady blue, dim    somebody is taking the stream (a viewer is connected
 *                       and playing; through Home Assistant that is: the
 *                       picture is open somewhere, or was a moment ago)
 *   steady red, dim     privacy: the picture and the microphone are switched
 *                       off (the setting "privacy")
 *   a colour, steady    the light is used as a lamp (the settings "light" and
 *                       "light-colour", from the control service). A fault,
 *                       privacy and "identify" come before it; "stream in
 *                       use" does not
 *   red and green,      something is wrong: no picture is coming from the
 *   flashing            video chip, the stream program is not running, or the
 *                       camera has no address on any network
 *   blue and green,     unclaimed: the camera has no login and waits to be
 *   slow pulse          given one (Amazon's own "set me up" pattern). The
 *                       same in set-up mode, when the camera is a Wi-Fi
 *                       network of its own and waits to be given one
 *                       (native/setup-init.sh; the file /tmp/wifid/setup-mode,
 *                       or the one named by $LEDD_SETUP_FILE in tests)
 *   white, quick        "identify": asked for from the control service, ten
 *   flashing            seconds, to tell one camera from another. Also while
 *                       the button has been held for two seconds or more:
 *                       keep holding to ten for a reset (native/keyd.c),
 *                       and for three seconds after three brief presses
 *                       (maintenance access switched on)
 *   blue, flashing      still starting. That is the bootloader's own program
 *                       in the light's chip; ledd leaves it alone until the
 *                       camera is first seen working, or for two minutes
 *
 * The steady light can be switched off with the setting "status-light" (a 0
 * in that file of the settings directory); a fault still flashes.
 *
 * Where it gets this from:
 *   - the state file, written by rtspserve every two seconds and at every
 *     change: "clients=<n>" (viewers playing) and "video=<0|1>" (picture
 *     arriving from the chip). A file older than six seconds counts as "the
 *     stream program is not running".
 *   - the network interfaces: one address that is not a link-local one
 *   - "<state file's directory>/identify": touched by the control service
 * A fault has to last ten seconds before the light says so (the stream
 * restarts itself now and then, and that takes a few seconds).
 *
 * The light is an LP5562 that runs small programs by itself. The kernel's
 * driver gives us "led_pattern" on the chip (0: stop the program, 3: Amazon's
 * red-and-green error flashing) and "brightness" for R, G and B. Nothing
 * else on this camera touches it once the bootloader has started it flashing
 * blue, which is why ledd exists.
 *
 * Runs as root (the pattern file takes writes from root only); reads two
 * small files and writes four sysfs files, nothing else. Static, glibc.
 */
#include <fcntl.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define TICK_MS 250
#define STALE_S 6		/* state file older than this: the stream program is gone */
#define FAULT_AFTER_MS 10000	/* a fault must last this long before it shows */
#define STARTING_MS 120000	/* how long "not working yet" is still "starting" */
#define IDENTIFY_S 10
#define IN_USE_LEVEL 40		/* of 255, blue */
#define IDENTIFY_LEVEL 90	/* of 255, all three */
#define PRIVACY_LEVEL 40	/* of 255, red */
#define LAMP_COLOUR_MAX 0xffffff
#define PATTERN_STOP 0
#define PATTERN_SETUP 2
#define PATTERN_FAULT 3

enum mode { STARTING, OFF, IN_USE, FAULT, IDENTIFY, UNCLAIMED, PRIVACY, LAMP };
static const char *const mode_names[] = { "starting", "off", "stream in use", "fault", "identify", "unclaimed",
					  "privacy", "lamp" };
static const char *keyd_dir = "/tmp/keyd";
static const char *setup_file = "/tmp/wifid/setup-mode";

static int keyd_flag(const char *name)
{
	char path[260];

	snprintf(path, sizeof(path), "%s/%s", keyd_dir, name);
	return access(path, F_OK) == 0;
}

static const char *leds_dir = "/sys/class/leds";
static const char *pattern_file = "/sys/bus/i2c/devices/0-0030/led_pattern";

/* Milliseconds on the clock that only runs forward. "long long": a 32-bit
 * long, which is what this camera has, overflows after 24.86 days. */
static long long now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

static void put(const char *path, int value)
{
	char text[16];
	int fd = open(path, O_WRONLY), n;

	if (fd < 0)
		return;
	n = snprintf(text, sizeof(text), "%d\n", value);
	if (write(fd, text, n) != n)
		fprintf(stderr, "ledd: could not write %s\n", path);
	close(fd);
}

static void colour(int r, int g, int b)
{
	char path[200];

	snprintf(path, sizeof(path), "%s/R/brightness", leds_dir);
	put(path, r);
	snprintf(path, sizeof(path), "%s/G/brightness", leds_dir);
	put(path, g);
	snprintf(path, sizeof(path), "%s/B/brightness", leds_dir);
	put(path, b);
}

/* Seconds since the file was last written, or -1 when there is none. */
static long age_of(const char *path)
{
	struct stat st;
	time_t now = time(NULL);

	if (stat(path, &st) < 0)
		return -1;
	return now >= st.st_mtime ? (long)(now - st.st_mtime) : 0;
}

/* clients= and video= from the state file; 0 when it could be read. */
static int read_state(const char *path, int *clients, int *video)
{
	FILE *f = fopen(path, "r");
	char line[64];

	*clients = *video = 0;
	if (!f)
		return -1;
	while (fgets(line, sizeof(line), f)) {
		if (!strncmp(line, "clients=", 8))
			*clients = atoi(line + 8);
		else if (!strncmp(line, "video=", 6))
			*video = atoi(line + 6);
	}
	fclose(f);
	return 0;
}

/* Is the steady light wanted? Yes unless the setting says 0. */
static int light_wanted(const char *settings_dir)
{
	char path[200], c = '1';
	int fd;

	snprintf(path, sizeof(path), "%s/status-light", settings_dir);
	fd = open(path, O_RDONLY);
	if (fd >= 0) {
		if (read(fd, &c, 1) != 1)
			c = '1';
		close(fd);
	}
	return c != '0';
}

/* The number in a setting's file, 0 to max; anything else, or no file: the
 * fallback. */
static long setting(const char *settings_dir, const char *name, long fallback, long max)
{
	char path[200], text[16];
	char *end;
	long v;
	int fd, n;

	snprintf(path, sizeof(path), "%s/%s", settings_dir, name);
	fd = open(path, O_RDONLY);
	if (fd < 0)
		return fallback;
	n = read(fd, text, sizeof(text) - 1);
	close(fd);
	if (n <= 0)
		return fallback;
	text[n] = 0;
	v = strtol(text, &end, 10);
	return end == text || v < 0 || v > max ? fallback : v;
}

/* Has any interface an IPv4 address that is not loopback or link-local? */
static int on_a_network(void)
{
	struct ifaddrs *list, *i;
	int yes = 0;

	if (getifaddrs(&list) < 0)
		return 0;
	for (i = list; i; i = i->ifa_next) {
		struct sockaddr_in *a = (struct sockaddr_in *)i->ifa_addr;

		if (!a || a->sin_family != AF_INET || !(i->ifa_flags & IFF_UP) || (i->ifa_flags & IFF_LOOPBACK))
			continue;
		if ((ntohl(a->sin_addr.s_addr) >> 16) != 0xa9fe)
			yes = 1;
	}
	freeifaddrs(list);
	return yes;
}

int main(int argc, char **argv)
{
	char identify[220], *slash;
	const char *state_file, *settings_dir;
	enum mode shown = STARTING;
	long long started = now_ms(), bad_since = -1;
	long tick = 0;
	int ever_well = 0, net = 0, wanted = 1, private = 0, lamp = 0;
	long lamp_colour = 0, lamp_shown = -1;

	if (argc < 3 || argc > 6) {
		fprintf(stderr, "usage: ledd <state file> <settings dir> [<leds dir> [<pattern file> [<keyd's dir>]]]\n");
		return 1;
	}
	state_file = argv[1];
	settings_dir = argv[2];
	if (strlen(state_file) > 180 || strlen(settings_dir) > 180) {
		fprintf(stderr, "ledd: a path is too long\n");
		return 1;
	}
	if (argc > 3)
		leds_dir = argv[3];
	if (argc > 4)
		pattern_file = argv[4];
	if (argc > 5 && strlen(argv[5]) < 200)
		keyd_dir = argv[5];
	if (getenv("LEDD_SETUP_FILE"))
		setup_file = getenv("LEDD_SETUP_FILE");
	snprintf(identify, sizeof(identify), "%s", state_file);
	slash = strrchr(identify, '/');
	snprintf(slash ? slash + 1 : identify, 10, "identify");
	fprintf(stderr, "ledd: watching %s; the light stays as the bootloader left it until the camera is seen working\n",
		state_file);

	for (;; tick++) {
		enum mode want;
		long long now = now_ms();
		long age, id_age;
		int clients = 0, video = 0, well;

		/* the slower things once a second */
		if (tick % (1000 / TICK_MS) == 0) {
			net = on_a_network();
			wanted = light_wanted(settings_dir);
			private = setting(settings_dir, "privacy", 0, 1) == 1;
			lamp = setting(settings_dir, "light", 0, 1) == 1;
			lamp_colour = setting(settings_dir, "light-colour", LAMP_COLOUR_MAX, LAMP_COLOUR_MAX);
		}
		age = age_of(state_file);
		well = age >= 0 && age <= STALE_S && read_state(state_file, &clients, &video) == 0 && video && net;
		/* with privacy on there is no stream program and no picture, and
		 * that is as it should be: only the network can be wrong then */
		if (private)
			well = net;
		if (well) {
			ever_well = 1;
			bad_since = -1;
		} else {
			clients = 0;
			if (bad_since < 0)
				bad_since = now;
		}
		id_age = age_of(identify);
		if ((id_age >= 0 && id_age < IDENTIFY_S) || keyd_flag("holding") || keyd_flag("ack"))
			want = IDENTIFY;
		else if (access(setup_file, F_OK) == 0)
			want = UNCLAIMED;
		else if (well)
			want = keyd_flag("unclaimed") ? UNCLAIMED : private ? PRIVACY : lamp ? LAMP :
			       clients > 0 && wanted ? IN_USE : OFF;
		else if (!ever_well && now - started < STARTING_MS)
			want = STARTING;
		else if (now - bad_since >= FAULT_AFTER_MS)
			want = FAULT;
		else
			want = shown == IDENTIFY ? OFF : shown;	/* a short gap: no change yet */

		if (want == IDENTIFY) {
			int on = (tick / 1) % 2 == 0;	/* on and off, a tick each */

			if (shown != IDENTIFY)
				put(pattern_file, PATTERN_STOP);
			colour(on ? IDENTIFY_LEVEL : 0, on ? IDENTIFY_LEVEL : 0, on ? IDENTIFY_LEVEL : 0);
		} else if (want == LAMP) {
			if (shown != LAMP || lamp_colour != lamp_shown) {
				put(pattern_file, PATTERN_STOP);
				colour(lamp_colour >> 16 & 255, lamp_colour >> 8 & 255, lamp_colour & 255);
				lamp_shown = lamp_colour;
			}
		} else if (want != shown) {
			switch (want) {
			case OFF:
				put(pattern_file, PATTERN_STOP);
				colour(0, 0, 0);
				break;
			case IN_USE:
				put(pattern_file, PATTERN_STOP);
				colour(0, 0, IN_USE_LEVEL);
				break;
			case PRIVACY:
				put(pattern_file, PATTERN_STOP);
				colour(PRIVACY_LEVEL, 0, 0);
				break;
			case FAULT:
				put(pattern_file, PATTERN_STOP);
				colour(0, 0, 0);
				put(pattern_file, PATTERN_FAULT);
				break;
			case UNCLAIMED:
				put(pattern_file, PATTERN_STOP);
				colour(0, 0, 0);
				put(pattern_file, PATTERN_SETUP);
				break;
			default:
				break;
			}
		}
		if (want != shown) {
			/* viewers come and go all day: only the rarer changes are written down */
			if (want == FAULT || shown == FAULT || shown == STARTING || want == UNCLAIMED || shown == UNCLAIMED ||
			    want == PRIVACY || shown == PRIVACY || want == LAMP || shown == LAMP)
				fprintf(stderr, "ledd: %s -> %s%s\n", mode_names[shown], mode_names[want],
					want != FAULT ? "" : age < 0 || age > STALE_S ? " (the stream program is not reporting)" :
					!net ? " (no network address)" : " (no picture from the video chip)");
			shown = want;
		}
		usleep(TICK_MS * 1000);
	}
}
