/*
 * gstrun: run a GStreamer pipeline description on the camera for a while,
 * using the GStreamer 1.0 libraries and Amazon's plugins that are already in
 * /system/lib (there is no gst-launch on the camera).
 *
 *   gstrun <seconds> "<pipeline description>"      (0 seconds: until an error)
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *          <motion sensitivity file> <motion state file>
 *
 * With the last three: once a second the file is read, and when the number
 * in it has changed (no file counts as 0), that property of that element is
 * set to it, as if it had been written in the pipeline description. This is
 * how day and night can be forced while the stream runs: the element is
 * Amazon's night vision, the property "override-state" (0 automatic, 1 day,
 * 2 night), the file one that speakd writes.
 *
 * With the last two as well: the brightness of the infrared LEDs. They hang
 * on a PWM output of the video chip, and Amazon's night vision element sets
 * it by itself: 50 % when it goes to night, other values as it steps through
 * its night states (its property "current-state": 1 day, 2 night, 3 and 4
 * "night d1/d2", 5 "night max", 6 "night maxdown", 7 "night off"). While the
 * "fixed" file holds 1, this program sets the output to the level file's
 * percentage (0 to 100; 0 is off) whenever the element is in a night state:
 * at once when the state, the level or the choice changes, again a few times
 * over the next seconds (the element sets its own value around a change, and
 * what the chip holds cannot be read back: gc6500_get_ir_led_power() of
 * Amazon's library takes its lock twice and never returns), and once a minute
 * after that. While the file holds 0 or is missing, nothing is touched and
 * the element does as it always did; at the change from fixed back to that,
 * the output is put to the element's own 50 % once.
 *
 * With the last two as well: motion. Amazon's own motion detector is on the
 * camera (the element "motiondetect", /system/lib/gstreamer-1.0): it reads
 * the video chip's SECOND output (/dev/video1), on which the chip sends, for
 * every frame, its encoder's analysis of the picture (146 kB; the detector
 * judges by a map of one byte per macroblock, 80 x 45 of them, at the start
 * of it), and decides from that whether something moves. It needs no
 * decoding of the picture and costs next to nothing. For every frame it
 * puts out a record of 232 bytes ("MOTN"; output-mode=0), of which this
 * program reads three 32-bit words (found by replaying recorded frames with
 * movement written into them, tools/motion_replay.py):
 *     word 9    1 while the detector says there is motion (it says so about
 *               a third of a second after it starts and until about two
 *               seconds after it stops)
 *     word 49   how much, 0 to about 250 (the detector's own running level)
 *     word 13   the sensitivity it is working with
 * (The event "GstMotionDetectEvent" that Amazon's video service listened for
 * is not sent in this mode: tried, 30 Nov 2026.)
 * When the pipeline has an element named "Motion" (that detector) followed
 * by one named "MotionSink", this program
 *   - sets the detector's "sensitivity" from the number in the sensitivity
 *     file (0 to 100: 0 off, 33 low, 66 medium, 100 high; no file: 66), at
 *     the start and whenever it changes
 *   - reads the records as they pass into the sink and keeps the state file:
 *         motion=1          0 or 1
 *         count=7           how often motion has started since the stream did
 *         changed=1234      when it last changed, seconds since the camera started
 *         level=40          the highest level of the last two seconds
 *     The file is written at every change and every two seconds, so that
 *     its age tells a reader whether the detector is alive. Motion is held
 *     for ten seconds after the detector's last "motion" frame: whoever
 *     asks every few seconds does not miss a short movement.
 *   - holds the state at "no motion" for a few seconds after night vision
 *     changes between day and night, and after that until the detector has
 *     said "still" once: the filter moving and the infrared LEDs coming on
 *     are not something moving in the room.
 * The state file must lie in a directory that only root can write: this
 * program is root. It is made new each time and never opened through a link.
 *
 * Linked against the camera's own libraries (bionic); see bionic_crt.h and
 * build.sh. Messages go to stderr so that stdout can carry data (fdsink fd=1).
 */

/* from the camera's libc.so */
int dprintf(int fd, const char *fmt, ...);
int atoi(const char *s);
unsigned int sleep(unsigned int s);

/* from libglib-2.0.so and libgstreamer-1.0.so; only what is used */
typedef struct {
	unsigned int domain;
	int code;
	char *message;
} GError;
typedef struct GstElement GstElement;
typedef struct GstBus GstBus;
typedef struct GstMessage GstMessage;

void gst_init(int *argc, char ***argv);
GstElement *gst_parse_launch(const char *description, GError **error);
int gst_element_set_state(GstElement *element, int state);
GstBus *gst_element_get_bus(GstElement *element);
GstMessage *gst_bus_timed_pop_filtered(GstBus *bus, unsigned long long timeout_ns, int types);
void gst_message_parse_error(GstMessage *message, GError **gerror, char **debug);
GstElement *gst_bin_get_by_name(GstElement *bin, const char *name);
void gst_util_set_object_arg(void *object, const char *name, const char *value);
void gst_object_unref(void *object);
void g_object_get(void *object, const char *first_property_name, ...);
typedef struct GstPad GstPad;
/* what a pad probe is handed; only the start of it is used (32-bit) */
typedef struct {
	unsigned int type;
	unsigned long id;
	void *data;
} GstPadProbeInfo;
GstPad *gst_element_get_static_pad(GstElement *element, const char *name);
unsigned long gst_pad_add_probe(GstPad *pad, unsigned int mask, int (*callback)(GstPad *, GstPadProbeInfo *, void *),
				void *user_data, void (*destroy)(void *));
unsigned int gst_buffer_extract(void *buffer, unsigned int offset, void *dest, unsigned int size);
int clock_gettime(int clock, long *seconds_and_nanoseconds);
int rename(const char *from, const char *to);
int fchmod(int fd, unsigned int mode);
int unlink(const char *path);

/* from libgc6500util.so */
void *gc6500_create_context(void);
int gc6500_set_ir_led_power(void *context, unsigned int percent);

/*
 * A stand-in for /proc/idme/alscal.
 *
 * Amazon's library for the video chip (libgc6500util.so) reads the light
 * sensor's calibration from /proc/idme/alscal every time it takes a reading.
 * On this camera the kernel never creates /proc/idme: it reads the identity
 * store before the eMMC has appeared. Without the file every reading fails
 * and their night vision element (gc6500nightvision) does nothing.
 *
 * So: when the pipeline uses night vision, this program reads that one entry
 * ("alscal", world-readable by Amazon's own table) from the identity store
 * into /tmp/alscal, and it provides open() and fopen(). The dynamic linker
 * looks in the main program first, so the library's calls land here; the one
 * path is answered with our file; every other call is carried out here as
 * the C library would (a plain system call, and fdopen() for fopen()).
 * Nothing else of the identity store is kept or printed.
 */
int strcmp(const char *a, const char *b);
int strncmp(const char *a, const char *b, unsigned int n);
char *strstr(const char *a, const char *b);
char *strcpy(char *to, const char *from);
void *memset(void *p, int c, unsigned int n);
int read(int fd, void *p, unsigned int n);
int write(int fd, const void *p, unsigned int n);
int close(int fd);
long syscall(long number, ...);
typedef struct FILE FILE;
FILE *fdopen(int fd, const char *mode);

#define ALS_PROC "/proc/idme/alscal"
#define ALS_FILE "/tmp/alscal"
#define IDME_DEV "/dev/block/mmcblk0boot1"

static const char *stand_in(const char *path)
{
	return path && !strcmp(path, ALS_PROC) ? ALS_FILE : path;
}

/* MIPS o32 numbers: open is system call 4005; O_LARGEFILE is 0x2000. */
int open(const char *path, int flags, int mode)
{
	return syscall(4005, stand_in(path), flags | 0x2000, mode);
}

FILE *fopen(const char *path, const char *mode)
{
	int flags, fd, plus = 0, i;
	FILE *f;

	if (!path || !mode)
		return 0;
	for (i = 1; mode[i]; i++)
		if (mode[i] == '+')
			plus = 1;
	if (mode[0] == 'r')
		flags = plus ? 2 : 0;			/* read, or read and write */
	else if (mode[0] == 'w')
		flags = (plus ? 2 : 1) | 0x100 | 0x200;	/* create, truncate */
	else if (mode[0] == 'a')
		flags = (plus ? 2 : 1) | 0x100 | 0x8;	/* create, append */
	else
		return 0;
	fd = open(path, flags, 0666);
	if (fd < 0)
		return 0;
	f = fdopen(fd, mode);
	if (!f)
		close(fd);
	return f;
}

/* The identity store: "beefdeed", 4 bytes version, 4 bytes count, then per
 * entry 16 bytes name, 3 x 4 bytes (size, exportable, permission), data. */
static void prepare_alscal(void)
{
	static unsigned char buf[0x4000];
	int fd = open(IDME_DEV, 0, 0), got = 0, n, len = -1;
	unsigned int i, items, off = 16;

	if (fd < 0) {
		dprintf(2, "gstrun: cannot open the identity store; no light sensor calibration\n");
		return;
	}
	while (got < (int)sizeof(buf) && (n = read(fd, buf + got, sizeof(buf) - got)) > 0)
		got += n;
	close(fd);
	if (got >= 16 && !strncmp((const char *)buf, "beefdeed", 8)) {
		items = buf[12] | buf[13] << 8 | buf[14] << 16 | (unsigned int)buf[15] << 24;
		for (i = 0; i < items && off + 28 <= (unsigned int)got; i++) {
			const unsigned char *e = buf + off;
			unsigned int size = e[16] | e[17] << 8 | e[18] << 16 | (unsigned int)e[19] << 24;

			if (size > (unsigned int)got - off - 28)
				break;
			if (!strncmp((const char *)e, "alscal", 7)) {
				for (len = 0; len < (int)size && e[28 + len]; len++)
					;
				fd = open(ALS_FILE, 0x301, 0444);	/* write, create, truncate (MIPS) */
				if (fd < 0 || write(fd, e + 28, len) != len)
					len = -1;
				if (fd >= 0)
					close(fd);
				break;
			}
			off += 28 + size;
		}
	}
	memset(buf, 0, sizeof(buf));
	if (len < 0)
		dprintf(2, "gstrun: no light sensor calibration found in the identity store\n");
	else
		dprintf(2, "gstrun: light sensor calibration (%d bytes) put in " ALS_FILE "\n", len);
}

/* The number in the file (digits only, at most six; none or no file: 0), and
 * the property set to it when it is not what was set last. */
static void follow_setting(GstElement *pipe, const char *element, const char *property, const char *file,
			   char *applied)
{
	char now[8];
	int fd = open(file, 0, 0), n = 0, i;
	GstElement *e;

	if (fd >= 0) {
		n = read(fd, now, sizeof(now) - 2);
		close(fd);
	}
	for (i = 0; i < n && now[i] >= '0' && now[i] <= '9'; i++)
		;
	now[i] = 0;
	if (!i) {
		now[0] = '0';
		now[1] = 0;
	}
	if (!strcmp(now, applied))
		return;
	strcpy(applied, now);
	e = gst_bin_get_by_name(pipe, element);
	if (!e) {
		dprintf(2, "gstrun: no element named %s in the pipeline\n", element);
		return;
	}
	gst_util_set_object_arg(e, property, now);
	gst_object_unref(e);
	dprintf(2, "gstrun: %s of %s set to %s\n", property, element, now);
}

/* The number in a file: digits only, at most max; anything else, or no
 * file: the fallback. */
static int read_number(const char *file, int fallback, int max)
{
	char text[8];
	int fd = open(file, 0, 0), n = 0, i, v = 0;

	if (fd < 0)
		return fallback;
	n = read(fd, text, sizeof(text) - 1);
	close(fd);
	for (i = 0; i < n && text[i] >= '0' && text[i] <= '9'; i++)
		v = v * 10 + (text[i] - '0');
	if (!i || v > max)
		return fallback;
	return v;
}

#define TICKS 4			/* looks a second */
#define NV_NIGHT_FIRST 2	/* the element's night states: 2 to 7 */
#define NV_NIGHT_LAST 7
#define IR_ELEMENT_NIGHT 50	/* what the element sets when it goes to night */
#define IR_REPEATS (5 * TICKS)	/* after a change: set it for this many looks */
#define IR_KEEP (60 * TICKS)	/* and then once in this many */

static void follow_infrared(GstElement *pipe, const char *element, const char *fixed_file, const char *level_file)
{
	static void *context;
	static int last_state = -1, last_fixed, last_level = -1, repeats, since;
	int state = 0, fixed = read_number(fixed_file, 0, 1), level = read_number(level_file, IR_ELEMENT_NIGHT, 100);
	int night, r;
	GstElement *e = gst_bin_get_by_name(pipe, element);

	if (!e)
		return;
	g_object_get(e, "current-state", &state, (char *)0);
	gst_object_unref(e);
	night = state >= NV_NIGHT_FIRST && state <= NV_NIGHT_LAST;
	if (state != last_state)
		dprintf(2, "gstrun: night vision state %d (%s)\n", state, night ? "night" : "day");
	if (fixed && night) {
		if (state != last_state || !last_fixed || level != last_level)
			repeats = IR_REPEATS;
		else if (++since >= IR_KEEP)
			repeats = 1;
	} else if (!fixed && last_fixed && night) {
		level = IR_ELEMENT_NIGHT;	/* back to the element: its own value, once */
		repeats = 1;
	} else {
		repeats = 0;
	}
	if (repeats > 0) {
		if (!context)
			context = gc6500_create_context();
		r = context ? gc6500_set_ir_led_power(context, level) : -1;
		if (repeats == IR_REPEATS || repeats == 1 || r)
			dprintf(2, "gstrun: infrared LEDs %s %d %% (returned %d)\n", fixed ? "fixed at" : "handed back at", level, r);
		repeats--;
		since = 0;
	}
	last_state = state;
	last_fixed = fixed;
	last_level = level;
}

/* ---- motion ---- */
#define GST_PAD_PROBE_TYPE_BUFFER (1 << 4)
#define GST_PAD_PROBE_OK 1
#define MOTION_SENSITIVITY_DEFAULT 66	/* "medium" in Amazon's configuration */
#define MOTION_QUIET_AFTER_NV (5 * TICKS)	/* looks without motion after day/night changed */
#define MOTION_HOLD (10 * TICKS)	/* looks that motion is held after the detector's last */
#define MOTION_WRITE_EVERY (2 * TICKS)	/* the state file is written at least this often */
#define MOTION_SILENT (5 * TICKS)	/* no record for this long: the detector is not running */
/* the detector's record for a frame: 58 words, little-endian */
#define MOTN_WORDS 58
#define MOTN_MAGIC 0x4e544f4du		/* "MOTN" */
#define MOTN_PAYLOAD 216		/* word 2: the bytes after the first four words */
#define MOTN_IS_MOTION 9
#define MOTN_LEVEL 49

static volatile int motion_flag;		/* the last record's "motion" */
static volatile unsigned int motion_level;	/* the highest level since it was last taken */
static volatile unsigned int motion_records;	/* records seen */

/* Runs in the pipeline's thread, for every buffer that reaches the sink. */
static int motion_record(GstPad *pad, GstPadProbeInfo *info, void *user)
{
	unsigned int w[MOTN_WORDS];

	(void)pad;
	(void)user;
	if (info && info->data && gst_buffer_extract(info->data, 0, w, sizeof(w)) == sizeof(w) && w[0] == MOTN_MAGIC &&
	    w[2] == MOTN_PAYLOAD) {
		motion_flag = w[MOTN_IS_MOTION] != 0;
		if (w[MOTN_LEVEL] > motion_level)
			motion_level = w[MOTN_LEVEL];
		motion_records++;
	}
	return GST_PAD_PROBE_OK;
}

/* 1 when the pipeline has the detector and its sink, and we are reading. */
static int motion_listen(GstElement *pipe)
{
	GstElement *sink = gst_bin_get_by_name(pipe, "MotionSink");
	GstPad *pad = sink ? gst_element_get_static_pad(sink, "sink") : 0;
	int ok = pad && gst_pad_add_probe(pad, GST_PAD_PROBE_TYPE_BUFFER, motion_record, 0, 0);

	if (pad)
		gst_object_unref(pad);
	if (sink)
		gst_object_unref(sink);
	return ok;
}

static void motion_write(const char *file, int on, unsigned int count, long changed, unsigned int level)
{
	char tmp[200], *p = tmp;
	const char *q = file;
	int fd;

	while (*q && p < tmp + sizeof(tmp) - 5)
		*p++ = *q++;
	strcpy(p, ".new");
	/* a new file every time, and never through a link: whatever stands at
	 * that name is taken away first, and the open refuses to follow one.
	 * (The directory is root's anyway, see native/rtsp-init.sh.)
	 * MIPS: write 1, create 0x100, exclusive 0x400, no link 0x20000. */
	unlink(tmp);
	fd = open(tmp, 0x20501, 0644);
	if (fd < 0)
		return;
	fchmod(fd, 0644);	/* whatever the mask is: the control service, not root, reads this */
	dprintf(fd, "motion=%d\ncount=%u\nchanged=%ld\nlevel=%u\n", on, count, changed, level);
	close(fd);
	rename(tmp, file);
}

static void follow_motion(GstElement *pipe, const char *sensitivity_file, const char *state_file, int tick)
{
	static int sensitivity = -1, shown = -1, last_nv = -1, quiet, hold, silent, since_write, armed = 1;
	static unsigned int count, seen_records;
	static long changed;
	int want, nv = 0, on;
	GstElement *e;

	if (tick % TICKS == 0) {
		want = read_number(sensitivity_file, MOTION_SENSITIVITY_DEFAULT, 100);
		if (want != sensitivity) {
			char text[8];

			e = gst_bin_get_by_name(pipe, "Motion");
			if (e) {
				text[0] = '0' + want / 100;
				text[1] = '0' + want / 10 % 10;
				text[2] = '0' + want % 10;
				text[3] = 0;
				gst_util_set_object_arg(e, "sensitivity", text + (want < 10 ? 2 : want < 100 ? 1 : 0));
				gst_object_unref(e);
				dprintf(2, "gstrun: motion sensitivity set to %d\n", want);
			}
			sensitivity = want;
		}
	}
	/* day or night? a change of it is not motion */
	e = gst_bin_get_by_name(pipe, "NightVision");
	if (e) {
		g_object_get(e, "current-state", &nv, (char *)0);
		gst_object_unref(e);
		nv = nv >= NV_NIGHT_FIRST && nv <= NV_NIGHT_LAST;
		if (last_nv >= 0 && nv != last_nv) {
			quiet = MOTION_QUIET_AFTER_NV;
			hold = 0;
			armed = 0;	/* and not again until the detector has said "still" once */
		}
		last_nv = nv;
	}
	if (quiet > 0)
		quiet--;
	/* is the detector still sending records? */
	if (motion_records != seen_records) {
		seen_records = motion_records;
		silent = 0;
	} else if (silent < MOTION_SILENT) {
		silent++;
	}
	if (!motion_flag && !quiet)
		armed = 1;
	if (motion_flag && armed && silent < MOTION_SILENT && !quiet && sensitivity > 0)
		hold = MOTION_HOLD;
	else if (hold > 0)
		hold--;
	on = hold > 0;
	since_write++;
	if (on != shown || since_write >= MOTION_WRITE_EVERY) {
		unsigned int level = motion_level;
		long now[2] = { 0, 0 };

		motion_level = 0;
		if (on != shown) {
			clock_gettime(1, now);	/* the clock that only runs forward */
			changed = now[0];
			if (on)
				count++;
			dprintf(2, "gstrun: motion %s\n", on ? "STARTED" : shown < 0 ? "state file written (none)" : "ended");
			shown = on;
		}
		/* a detector that has gone silent leaves the file to grow old */
		if (silent < MOTION_SILENT || since_write < MOTION_WRITE_EVERY)
			motion_write(state_file, on, count, changed, level);
		since_write = 0;
	}
}

#define GST_STATE_NULL 1
#define GST_STATE_PLAYING 4
#define GST_MESSAGE_EOS (1 << 0)
#define GST_MESSAGE_ERROR (1 << 1)
#define SECOND 1000000000ULL

int main(int argc, char **argv, char **envp)
{
	GError *err = 0;
	GstElement *pipe;
	GstBus *bus;
	int seconds, i, r, failed = 0, tick, motion = 0;
	char applied[8] = "0";

	(void)envp;
	if (argc < 3) {
		dprintf(2, "usage: gstrun <seconds> \"<pipeline>\"\n");
		return 2;
	}
	seconds = atoi(argv[1]);
	if (strstr(argv[2], "nightvision"))
		prepare_alscal();
	gst_init(0, 0);
	pipe = gst_parse_launch(argv[2], &err);
	if (err) {
		/* gst_parse_launch can hand back a half-built pipeline with an error */
		dprintf(2, "gstrun: parse: %s\n", err->message);
		return 1;
	}
	if (!pipe)
		return 1;
	bus = gst_element_get_bus(pipe);
	if (!bus)
		return 1;
	if (argc >= 10) {
		motion = motion_listen(pipe);
		dprintf(2, "gstrun: motion detector %s\n", motion ? "found; reading its records" : "not in this pipeline");
	}
	r = gst_element_set_state(pipe, GST_STATE_PLAYING);
	dprintf(2, "gstrun: set PLAYING returned %d (0 is failure)\n", r);
	if (!r)
		return 1;
	for (tick = 0; seconds <= 0 || tick < seconds * TICKS; tick++) {
		GstMessage *m = gst_bus_timed_pop_filtered(bus, SECOND / TICKS,
							   GST_MESSAGE_ERROR | GST_MESSAGE_EOS);

		if (m) {
			char *dbg = 0;

			err = 0;
			gst_message_parse_error(m, &err, &dbg);
			/* an end-of-stream message leaves err unset */
			dprintf(2, "gstrun: %s: %s (%s)\n", err ? "ERROR" : "end of stream",
				err ? err->message : "", dbg ? dbg : "");
			failed = 1;
			break;
		}
		if (argc >= 6 && tick % TICKS == 0)
			follow_setting(pipe, argv[3], argv[4], argv[5], applied);
		if (argc >= 8)
			follow_infrared(pipe, argv[3], argv[6], argv[7]);
		if (motion)
			follow_motion(pipe, argv[8], argv[9], tick);
	}
	i = tick / TICKS;
	r = gst_element_set_state(pipe, GST_STATE_NULL);
	dprintf(2, "gstrun: stopped after %d s, set NULL returned %d\n", i, r);
	return failed;
}

#include "bionic_crt.h"
