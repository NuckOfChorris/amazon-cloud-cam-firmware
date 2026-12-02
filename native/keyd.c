/*
 * keyd: the button on the camera, and who may give the camera its login.
 *
 *   keyd <input device> <password file> <settings dir> <request file>
 *        <request owner's user id> <own dir> <restart command> [<window seconds>]
 *
 * (The last argument is for tests; the image does not give it. It also
 * shortens "pressed" to the same time and maintenance access to twice it.)
 *
 * The camera has one user name and password (the stream's and the control
 * service's). A camera without one is "unclaimed": nobody can see or change
 * anything, and it waits to be given a login. That is what this program
 * looks after, as root, so that the programs that talk to the network (which
 * are not root) cannot do it by themselves.
 *
 *   Button held for ten seconds   RESET: the login and the settings (speaker
 *                                 volume, microphone volume, night vision,
 *                                 status light, infrared brightness,
 *                                 motion sensitivity and the rest, "ssh"
 *                                 among them) are forgotten. The
 *                                 camera
 *                                 is unclaimed, and open to a claim for
 *                                 five minutes. The stored Wi-Fi networks
 *                                 are forgotten too (from release 1.5; the
 *                                 restart script tells wifid), and a
 *                                 camera without a cable then restarts as
 *                                 a network of its own: set-up mode. This
 *                                 is the step before a camera is given to
 *                                 somebody else. Not touched: the firmware
 *                                 and the key for remote administration.
 *   Button pressed briefly,       the camera is open to a claim for five
 *   camera unclaimed              minutes from now
 *   Button pressed briefly,       nothing
 *   camera claimed
 *   Button pressed briefly,       MAINTENANCE ACCESS: the SSH server (key
 *   three times within three      login only) runs for one hour from now,
 *   seconds                       whatever the setting "ssh" says. The
 *                                 light flashes white for three seconds.
 *                                 (native/ssh-init.sh starts and ends it.)
 *   Button pressed briefly,       SET-UP MODE: the camera restarts as a
 *   five times within five        Wi-Fi network of its own, with a page for
 *   seconds                       giving it a network (native/setup-init.sh).
 *                                 For a changed router or password; the
 *                                 login and the settings stay. The light
 *                                 flashes white for three seconds. (The
 *                                 third press of the five switches
 *                                 maintenance access on; the fifth takes
 *                                 that back.)
 *
 * Every brief press also says "somebody is at the camera": for five minutes
 * the updater accepts a signed image that is older than the one running
 * (native/otad.c), which it refuses otherwise.
 *
 * A claim: the control service (native/speakd.c), which receives the new
 * login from Home Assistant in encrypted form, puts "user:hash" into the
 * request file. keyd installs it as the password file only if all of this
 * holds: the camera is unclaimed, a button press has opened the five
 * minutes and they are not over, the file is a plain file owned by the
 * control service's user, and its one line is a user name of the allowed
 * letters, a colon and 32 hexadecimal digits. Then it runs the restart
 * command, which starts the stream and the control service again with the
 * new login. A request at any other time is deleted unread.
 *
 * What others can see, in keyd's own directory (root's, read-only to them):
 *   unclaimed   exists while the camera has no login
 *   window      exists while a claim would be accepted
 *   holding     exists while the button has been down for two seconds or
 *               more (the light flashes: keep holding to reset)
 *   pressed     exists for five minutes after a brief press
 *   ssh         exists for an hour after three brief presses
 *   ack         exists for three seconds after them (the light flashes)
 *   setup       exists from five brief presses on, until the restart they
 *               ask for (the Wi-Fi script, native/wifi-init.sh, sees it
 *               within five seconds and restarts the camera into set-up
 *               mode)
 *
 * The button is the kernel's input device "pie-buttons": key events, 1 for
 * down and 0 for up. Static, glibc (32-bit time: the kernel's event
 * structure is 16 bytes).
 */
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define HOLDING_MS 2000		/* from here on the light says "keep holding" */
#define RESET_MS 10000		/* held this long: reset */
#define WINDOW_MS 300000	/* how long a claim is accepted after a press */
#define PRESSED_MS 300000	/* how long a brief press counts as "somebody is here" */
#define TRIPLE_MS 3000		/* three brief presses within this: maintenance access */
#define SSH_MS 3600000		/* for this long */
#define FIVE_MS 5000		/* five brief presses within this: set-up mode */
#define ACK_MS 3000		/* and the light says so for this long */
#define USER_MAX 32

static const char *password_file, *settings_dir, *request_file, *own_dir, *restart_command;
static uid_t request_owner;
static int unclaimed;
static long long window_until = -1;	/* monotonic ms; -1: closed */
static long window_ms = WINDOW_MS;
static long pressed_ms = PRESSED_MS, ssh_ms = SSH_MS;
static long long pressed_until = -1, ssh_until = -1, ack_until = -1;
static long long presses[3] = { -1, -1, -1 };	/* when the last three brief presses ended */
static long long five[5] = { -1, -1, -1, -1, -1 };	/* and the last five */
static long long ssh_before = -1;	/* what ssh_until was before the last three presses set it */
static long five_ms = FIVE_MS;

/* The settings a reset forgets. The echo canceller's two switches are not
 * the owner's settings and stay. */
static const char *const forgotten[] = { "speaker-volume", "mic-volume", "night-vision", "status-light", "ir-fixed",
					 "ir-level", "motion-sensitivity", "flip", "mirror", "bitrate",
					 "key-frame-distance", "frame-rate", "privacy", "light", "light-colour",
					 "motion-zones", "record", "record-space", "ssh", "watchdog", "sound-baby-cry",
					 "sound-dog-bark", "sound-glass-break", "sound-smoke-alarm", "sound-anomaly",
					 "second-stream", "second-size", "second-frame-rate", "second-bitrate",
					 "sound-advance" };

/* Milliseconds on the clock that only runs forward. "long long": a 32-bit
 * long, which is what this camera has, overflows after 24.86 days. */
static long long now_ms(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

static void flag(const char *name, int on)
{
	char path[300];
	int fd;

	snprintf(path, sizeof(path), "%s/%s", own_dir, name);
	if (!on) {
		unlink(path);
		return;
	}
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd >= 0)
		close(fd);
}

static void open_window(long long now)
{
	window_until = now + window_ms;
	flag("window", 1);
}

static void close_window(void)
{
	window_until = -1;
	flag("window", 0);
}

/* Is there a password file with something in it? */
static int have_login(void)
{
	struct stat st;

	return stat(password_file, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0;
}

/* A brief press has ended. */
static void brief_press(long long now)
{
	pressed_until = now + pressed_ms;
	flag("pressed", 1);
	presses[0] = presses[1];
	presses[1] = presses[2];
	presses[2] = now;
	memmove(five, five + 1, 4 * sizeof(five[0]));
	five[4] = now;
	if (five[0] >= 0 && now - five[0] <= five_ms) {
		/* five: set-up mode. The third of them switched maintenance access
		 * on, which was not what was asked for. */
		memset(five, 0xff, sizeof(five));
		presses[0] = presses[1] = presses[2] = -1;
		ssh_until = ssh_before;
		flag("ssh", ssh_until >= 0);
		ack_until = now + ACK_MS;
		flag("ack", 1);
		flag("setup", 1);
		fprintf(stderr, "keyd: five presses: set-up mode is asked for\n");
		return;
	}
	if (presses[0] >= 0 && now - presses[0] <= TRIPLE_MS) {
		presses[0] = presses[1] = presses[2] = -1;
		ssh_before = ssh_until;
		ssh_until = now + ssh_ms;
		ack_until = now + ACK_MS;
		flag("ssh", 1);
		flag("ack", 1);
		fprintf(stderr, "keyd: three presses: maintenance access (SSH) for %ld s\n", ssh_ms / 1000);
	}
}

/* The marks that end by themselves. */
static void expire(long long now)
{
	if (pressed_until >= 0 && now >= pressed_until) {
		pressed_until = -1;
		flag("pressed", 0);
	}
	if (ssh_until >= 0 && now >= ssh_until) {
		ssh_until = -1;
		flag("ssh", 0);
		fprintf(stderr, "keyd: the time of maintenance access is over\n");
	}
	if (ack_until >= 0 && now >= ack_until) {
		ack_until = -1;
		flag("ack", 0);
	}
}

/* The script is told what happened ($KEYD_EVENT: "reset" or "claim"): after
 * a reset it also has the stored networks forgotten. */
static void restart_services(const char *event)
{
	pid_t pid = fork();

	if (pid == 0) {
		setenv("KEYD_EVENT", event, 1);
		execl("/system/bin/sh", "sh", "-c", restart_command, (char *)NULL);
		execl("/bin/sh", "sh", "-c", restart_command, (char *)NULL);
		_exit(127);
	}
	if (pid > 0)
		waitpid(pid, NULL, 0);
}

static void reset(long long now)
{
	char path[300];
	size_t i;

	unlink(password_file);
	for (i = 0; i < sizeof(forgotten) / sizeof(forgotten[0]); i++) {
		snprintf(path, sizeof(path), "%s/%s", settings_dir, forgotten[i]);
		unlink(path);
	}
	unlink(request_file);
	unclaimed = !have_login();
	flag("unclaimed", unclaimed);
	open_window(now);
	sync();
	fprintf(stderr, "keyd: RESET by the button: login and settings forgotten; open to a claim for %ld s\n",
		window_ms / 1000);
	restart_services("reset");
}

/* "user:32 hex digits" and a line end, nothing else; 0 when it is that. */
static int good_request(const char *line, size_t len)
{
	size_t i, user = 0;

	while (user < len && line[user] != ':')
		user++;
	if (user < 1 || user > USER_MAX || len != user + 1 + 32 + 1 || line[len - 1] != '\n')
		return -1;
	for (i = 0; i < user; i++)
		if (!(islower((unsigned char)line[i]) || isdigit((unsigned char)line[i]) || line[i] == '-' || line[i] == '_'))
			return -1;
	for (i = user + 1; i < len - 1; i++)
		if (!(isdigit((unsigned char)line[i]) || (line[i] >= 'a' && line[i] <= 'f')))
			return -1;
	return 0;
}

/* A request file has appeared: install it if everything is right; delete it
 * in every case. */
static void look_at_request(long long now)
{
	char line[USER_MAX + 40], tmp[300];
	struct stat st;
	ssize_t n;
	int fd, ok;

	if (lstat(request_file, &st) < 0)
		return;
	/* looked at through the open file, so that it cannot be swapped under us */
	fd = open(request_file, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
	if (fd < 0 || fstat(fd, &st) < 0) {
		if (fd >= 0)
			close(fd);
		unlink(request_file);
		return;
	}
	ok = unclaimed && window_until >= 0 && now < window_until && S_ISREG(st.st_mode) && st.st_uid == request_owner &&
	     st.st_size > 0 && st.st_size < (off_t)sizeof(line);
	if (!ok) {
		close(fd);
		unlink(request_file);
		fprintf(stderr, "keyd: a claim request was thrown away (%s)\n",
			!unclaimed ? "the camera has a login" : window_until < 0 || now >= window_until ?
			"the button has not been pressed in the last five minutes" : "not the file it should be");
		return;
	}
	n = read(fd, line, sizeof(line) - 1);
	close(fd);
	unlink(request_file);
	if (n <= 0 || good_request(line, n) < 0) {
		fprintf(stderr, "keyd: a claim request was thrown away (not a login line)\n");
		return;
	}
	snprintf(tmp, sizeof(tmp), "%s.new", password_file);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0600);
	if (fd < 0 || write(fd, line, n) != n || fsync(fd) < 0 || close(fd) < 0 || rename(tmp, password_file) < 0) {
		if (fd >= 0)
			close(fd);
		unlink(tmp);
		fprintf(stderr, "keyd: could not store the login (%s)\n", strerror(errno));
		return;
	}
	sync();
	memset(line, 0, sizeof(line));
	unclaimed = 0;
	flag("unclaimed", 0);
	close_window();
	fprintf(stderr, "keyd: CLAIMED: a login was installed; starting the services again\n");
	restart_services("claim");
}

int main(int argc, char **argv)
{
	long long down_at = -1;
	int fd = -1, did_reset = 0;

	if (argc != 8 && argc != 9) {
		fprintf(stderr, "usage: keyd <input device> <password file> <settings dir> <request file> "
				"<request owner's user id> <own dir> <restart command> [<window seconds>]\n");
		return 1;
	}
	password_file = argv[2];
	settings_dir = argv[3];
	request_file = argv[4];
	request_owner = (uid_t)atoi(argv[5]);
	own_dir = argv[6];
	restart_command = argv[7];
	if (argc == 9 && atoi(argv[8]) > 0 && atoi(argv[8]) <= WINDOW_MS / 1000) {
		window_ms = atoi(argv[8]) * 1000L;
		pressed_ms = window_ms;
		ssh_ms = 2 * window_ms;
	}
	if (strlen(password_file) > 250 || strlen(settings_dir) > 250 || strlen(own_dir) > 250) {
		fprintf(stderr, "keyd: a path is too long\n");
		return 1;
	}
	umask(022);
	mkdir(own_dir, 0755);
	chmod(own_dir, 0755);
	flag("window", 0);
	flag("holding", 0);
	flag("pressed", 0);
	flag("ssh", 0);
	flag("ack", 0);
	flag("setup", 0);
	unlink(request_file);
	unclaimed = !have_login();
	flag("unclaimed", unclaimed);
	fprintf(stderr, "keyd: the camera is %s; watching the button on %s\n", unclaimed ? "UNCLAIMED" : "claimed", argv[1]);

	for (;;) {
		struct pollfd p;
		long long now;
		int r;

		if (fd < 0) {
			fd = open(argv[1], O_RDONLY | O_NONBLOCK);
			if (fd < 0)
				usleep(500000);
		}
		p.fd = fd;
		p.events = POLLIN;
		r = fd >= 0 ? poll(&p, 1, 250) : 0;
		now = now_ms();
		if (r > 0 && (p.revents & POLLIN)) {
			struct input_event ev[16];
			ssize_t n = read(fd, ev, sizeof(ev));
			size_t i;

			for (i = 0; n > 0 && i < (size_t)n / sizeof(ev[0]); i++) {
				if (ev[i].type != EV_KEY)
					continue;
				if (ev[i].value == 1 && down_at < 0) {
					down_at = now;
					did_reset = 0;
				} else if (ev[i].value == 0 && down_at >= 0) {
					if (now - down_at < HOLDING_MS)
						brief_press(now);
					if (now - down_at < HOLDING_MS && unclaimed) {
						open_window(now);
						fprintf(stderr, "keyd: button pressed: open to a claim for %ld s\n",
							window_ms / 1000);
					}
					down_at = -1;
					flag("holding", 0);
				}
			}
		} else if (r > 0) {		/* the device went away */
			close(fd);
			fd = -1;
			usleep(500000);
			down_at = -1;
			flag("holding", 0);
		}
		if (down_at >= 0 && !did_reset) {
			if (now - down_at >= RESET_MS) {
				did_reset = 1;
				flag("holding", 0);
				reset(now);
			} else if (now - down_at >= HOLDING_MS) {
				flag("holding", 1);
			}
		}
		/* a login put there or taken away by other means (the owner's tool over
		 * SSH) is noticed too */
		if (unclaimed != !have_login()) {
			unclaimed = !have_login();
			flag("unclaimed", unclaimed);
			if (!unclaimed)
				close_window();
			fprintf(stderr, "keyd: the camera is now %s\n", unclaimed ? "UNCLAIMED" : "claimed");
		}
		if (window_until >= 0 && now >= window_until) {
			close_window();
			fprintf(stderr, "keyd: the time for a claim is over\n");
		}
		expire(now);
		look_at_request(now);
	}
}
