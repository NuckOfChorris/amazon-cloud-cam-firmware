/*
 * gstrun: run a GStreamer pipeline description on the camera for a while,
 * using the GStreamer 1.0 libraries and Amazon's plugins that are already in
 * /system/lib (there is no gst-launch on the camera).
 *
 *   gstrun list <element> [ready]   the element's properties: name, type,
 *                               what it is for (there is no gst-inspect
 *                               either), and the value of those that are a
 *                               structure. "ready": set the element up first
 *   gstrun <seconds> "<pipeline description>"      (0 seconds: until an error)
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *          <motion sensitivity file> <motion state file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *          <motion sensitivity file> <motion state file>
 *          <settings directory> <video device> <picture state file>
 *   gstrun <seconds> "<pipeline description>" <element name> <property> <file>
 *          <infrared "fixed" file> <infrared level file>
 *          <motion sensitivity file> <motion state file>
 *          <settings directory> <video device> <picture state file>
 *          <sound state file>
 *
 * With the sound state file: Amazon's sound detector is followed (see
 * "sounds" below), and the second, small stream (see "the second stream").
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
 * judges by a map of one byte per macroblock, 120 x 68 of them, at the start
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
 * With the last three as well:
 *   - picture settings. The video chip shows its settings to Linux as V4L2
 *     controls on the video device. Once a second the files below are read
 *     in the settings directory, and when a number has changed, the control
 *     is set (tested on the running stream, 30 Nov 2026: each acts at once):
 *         flip                 0 or 1     the picture upside down
 *         mirror               0 or 1     the picture left to right
 *         bitrate              kbit/s     the encoder's target
 *         key-frame-distance   frames     between two key frames
 *         frame-rate           a second   the encoder's frame rate
 *     No file: the control is left as the chip started it. (The chip's zoom,
 *     pan, tilt and crop controls exist too, and do nothing with Amazon's
 *     configuration of the chip: tried the same day.)
 *   - motion zones: parts of the picture in which the detector is to see
 *     nothing (a road, a tree in the wind). The file "motion-zones" holds up
 *     to four rectangles, "left,top,width,height" in per cent of the
 *     picture, separated by ";". They are handed to the detector's "zones"
 *     property as rectangles in pixels, at the start and whenever the file
 *     changes. (What that property means was found by replaying recorded
 *     frames, 30 Nov 2026: rectangles to IGNORE, [x, y, width, height] in
 *     pixels of the 1920 x 1080 picture; the detector takes fifteen.)
 *   - privacy. When the file "privacy" in that directory holds 1, this
 *     program switches the infrared LEDs off and ends with code 3: the
 *     pipeline, and with it every reader of the picture and the microphone,
 *     is gone. The stream script (native/rtsp-init.sh) does not start another
 *     while the file says so.
 *   - the picture state file, written every two seconds like the motion
 *     one and under the same rule (a directory of root's):
 *         night_state=1     the night vision element's state, as above
 *         light=57          the light sensor's reading in lux, taken every
 *                           ten seconds with Amazon's library; -1: no reading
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
int ioctl(int fd, int request, ...);
int snprintf(char *to, unsigned int size, const char *fmt, ...);
typedef struct GstStructure GstStructure;
const GstStructure *gst_message_get_structure(GstMessage *message);
const char *gst_structure_get_name(const GstStructure *structure);
char *gst_structure_to_string(const GstStructure *structure);
void gst_structure_free(GstStructure *structure);
void gst_mini_object_unref(void *mini_object);
void g_free(void *memory);
int gst_structure_get_int(const GstStructure *structure, const char *field, int *value);

/* from libgc6500util.so */
void *gc6500_create_context(void);
int gc6500_set_ir_led_power(void *context, unsigned int percent);
/* The light sensor's reading times "times" (1, 10 or 100) into *sample;
 * negative when it could not be read. (Arguments read from the library's
 * code: it refuses any other multiplier.) */
int gc6500_get_als_sample(void *context, int *sample, unsigned short times);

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
void *memcpy(void *to, const void *from, unsigned int n);
int write(int fd, const void *p, unsigned int n);
int close(int fd);
long syscall(long number, ...);
typedef struct FILE FILE;
FILE *fdopen(int fd, const char *mode);

#define ALS_PROC "/proc/idme/alscal"
#define ALS_FILE "/tmp/alscal"
#define IDME_DEV "/dev/block/mmcblk0boot1"

/*
 * A stand-in for the video chip's configuration.
 *
 * Amazon's library boots the chip at every start of the pipeline and sends
 * it /system/etc/geo/config.json: which processing objects the chip builds
 * (one H.264 encoder, the analysis output for motion, the sound path). When
 * the environment variable GEO_CONFIG names a file, the library is handed
 * that one instead, by the same means as the calibration above. The chip's
 * firmware knows more than Amazon's file asks of it.
 */
#define GEO_CONFIG_PATH "/system/etc/geo/config.json"
char *getenv(const char *name);
static const char *geo_config;

static const char *stand_in(const char *path)
{
	if (!path)
		return path;
	if (!strcmp(path, ALS_PROC))
		return ALS_FILE;
	if (geo_config && !strcmp(path, GEO_CONFIG_PATH))
		return geo_config;
	return path;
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

/* Amazon's library for the video chip: one context for everything here. */
static void *chip(void)
{
	static void *context;

	if (!context)
		context = gc6500_create_context();
	return context;
}

static int night_state = -1;	/* the night vision element's state as last read */

static void follow_infrared(GstElement *pipe, const char *element, const char *fixed_file, const char *level_file)
{
	static int last_state = -1, last_fixed, last_level = -1, repeats, since;
	int state = 0, fixed = read_number(fixed_file, 0, 1), level = read_number(level_file, IR_ELEMENT_NIGHT, 100);
	int night, r;
	GstElement *e = gst_bin_get_by_name(pipe, element);

	if (!e)
		return;
	g_object_get(e, "current-state", &state, (char *)0);
	gst_object_unref(e);
	night_state = state;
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
		r = chip() ? gc6500_set_ir_led_power(chip(), level) : -1;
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

/* A state file for the control service, which is not root: a few lines of
 * "key=value", readable by all. */
static void state_write(const char *file, const char *text)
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
	dprintf(fd, "%s", text);
	close(fd);
	rename(tmp, file);
}

static void motion_write(const char *file, int on, unsigned int count, long changed, unsigned int level)
{
	char text[120];

	snprintf(text, sizeof(text), "motion=%d\ncount=%u\nchanged=%ld\nlevel=%u\n", on, count, changed, level);
	state_write(file, text);
}

/* ---- picture settings, privacy, the picture state ---- */
#define VIDIOC_S_CTRL 0xc008561c	/* _IOWR('V', 28, struct v4l2_control); the same number on MIPS */
struct v4l2_control {
	unsigned int id;
	int value;
};

/* A setting's file name, the chip's control, the numbers allowed, and what
 * the number is multiplied by, or (negative) divided into. */
static const struct picture_setting {
	const char *name;
	unsigned int control;
	int min, max, scale;
} picture_settings[] = {
	{ "flip", 0x0c00007d, 0, 1, 1 },		/* "Vertical Flip" */
	/* "Horizontal Flip" is 1 in the picture as Amazon set it up: the
	 * sensor is mounted that way round. So "mirror" 0 is 1 there. */
	{ "mirror", 0x0c00007e, 0, 1, 0 },
	{ "bitrate", 0x0c000005, 200, 8000, 1000 },	/* "Bitrate", bits a second */
	{ "key-frame-distance", 0x0c00000a, 5, 300, 1 },	/* "GOP Length", frames */
	{ "frame-rate", 0x0c000001, 1, 30, -10000000 },	/* "frame interval", units of 100 ns */
};
#define PICTURE_SETTINGS (sizeof(picture_settings) / sizeof(picture_settings[0]))
#define LIGHT_EVERY (10 * TICKS)	/* looks between two readings of the light sensor */
#define LIGHT_TRIES 5			/* a reading that fails is tried again a second later, this often */
#define PICTURE_WRITE_EVERY (2 * TICKS)

static int setting_now(const char *dir, const char *name, int min, int max)
{
	char path[200];
	int v;

	snprintf(path, sizeof(path), "%s/%s", dir, name);
	v = read_number(path, -1, max);
	return v < min ? -1 : v;
}

static void follow_picture(const char *dir, const char *device)
{
	static int applied[PICTURE_SETTINGS], first = 1;
	unsigned int i;
	int fd = -1;

	if (first) {
		for (i = 0; i < PICTURE_SETTINGS; i++)
			applied[i] = -1;
		first = 0;
	}
	for (i = 0; i < PICTURE_SETTINGS; i++) {
		const struct picture_setting *p = &picture_settings[i];
		int v = setting_now(dir, p->name, p->min, p->max);
		struct v4l2_control c;

		if (v < 0 || v == applied[i])
			continue;
		applied[i] = v;
		if (fd < 0)
			fd = open(device, 2, 0);	/* read and write */
		if (fd < 0) {
			dprintf(2, "gstrun: cannot open %s for the picture settings\n", device);
			return;
		}
		c.id = p->control;
		c.value = p->scale > 0 ? v * p->scale : p->scale < 0 ? -p->scale / v : !v;
		dprintf(2, "gstrun: %s %d: control %08x set to %d (returned %d)\n", p->name, v, c.id, c.value,
			ioctl(fd, VIDIOC_S_CTRL, &c));
	}
	if (fd >= 0)
		close(fd);
}

/* ---- the second stream ----
 *
 * The video chip can encode the picture a second time, small, beside the
 * stream (found 30 Nov 2026, docs/reports/2026-11-30-second-stream.md).
 * Amazon's configuration of the chip asks for one encoder; ours is theirs
 * with two objects added (a scaler and a second H.264 encoder, on mux
 * channel CH2 with stream id 1) and their analysis output, which motion
 * reads, moved from CH2 / stream id 1 to CH3 / stream id 2: the encoders
 * have to have the low numbers. It is made here at every start from the
 * file on the camera (nothing of Amazon's is in our image) and handed to
 * the library like GEO_CONFIG.
 *
 * Only when the setting "second-stream" is 1; without it the chip gets
 * Amazon's file and everything is as it was. The second channel is started
 * a few seconds after the pipeline plays, with the V4L2 control "Channel
 * start" on /dev/video0, after its size, frame rate, bit rate and
 * key-frame distance have been set from the settings "second-size" (360 or
 * 720 lines), "second-frame-rate" and "second-bitrate" (kbit/s); those
 * three are followed while it runs. Its frames come out of the same source
 * element as the stream's, told apart by the stream id in the box header
 * (native/rtspserve.c serves them at /sub). A change of "second-stream"
 * itself ends the pipeline, to be built anew.
 */
#define SECOND_FILE "/tmp/motion/geo-second.json"	/* in a directory of root's */
#define SECOND_CONFIG_MAX 30000
#define SECOND_START_AFTER (5 * TICKS)	/* after the pipeline plays */
#define SECOND_FPS_DEFAULT 5
#define SECOND_FPS_MAX 15
#define SECOND_KBIT_DEFAULT 300
#define SECOND_KBIT_MIN 100
#define SECOND_KBIT_MAX 2000
#define SECOND_KEY_SECONDS 2		/* a key frame this often */
#define CTRL_CHANNEL_START 0x0c00006b
#define CTRL_SECOND_SIZE 0x0c000011		/* width << 16 | height */
#define CTRL_SECOND_INTERVAL 0x0c000012		/* frame interval, units of 100 ns */
#define CTRL_SECOND_BITRATE 0x0c000016		/* bits a second */
#define CTRL_SECOND_GOP 0x0c00001b		/* frames between key frames */
static const char second_objects[] =
	"\"nvppE2\": {\"type\": \"nvpp\", \"parent\": \"dewarpCH1\", \"maxWidth\": 1280, \"maxHeight\": 720, "
	"\"cropWidth\": 0, \"cropHeight\": 0, \"cropOffsetX\": 0, \"cropOffsetY\": 0, \"outWidth\": 1280, "
	"\"outHeight\": 720, \"stcPerOutputFrame\": 3000, \"maxPMEDSFactor\": 2, \"params\": {"
	"\"Q_NVPP_CMP_VID_PASSTHROUGH\": 0, \"Q_NVPP_CMP_HW_BYPASS_ALL_STAT\": 0, "
	"\"Q_NVPP_CMP_VARIABLE_FRAME_RATE\": 1, \"Q_NVPP_CMP_INITIAL_DELAY\": 3}},\n"
	"\"avcencE2\": {\"type\": \"avcenc\", \"parent\": \"nvppE2\", \"channel\": \"CH2\", \"streamId\": 1, "
	"\"maxWidth\": 1280, \"maxHeight\": 720, \"outputBufferSize\": 4000000, \"profile\": \"main\", "
	"\"level\": 31, \"gopSize\": 30, \"bitRate\": 1000000, \"perfLevel\": 4, \"maxFrameSize\": 80000, "
	"\"rateControl\": \"BUFFER_MODEL\", \"RCBufferSizeBits\": 1200000, \"pmeEnable\": 1},\n";
static int second_have;		/* this pipeline was started with our configuration */

/* Before the pipeline starts: when the second stream is wanted, make the
 * chip's configuration with it and have the library take that one. */
static void prepare_second(const char *dir)
{
	static char in[SECOND_CONFIG_MAX + 1], out[SECOND_CONFIG_MAX + sizeof(second_objects) + 1];
	char *at, *raw, *channel, *id;
	int fd, n;

	if (setting_now(dir, "second-stream", 0, 1) != 1)
		return;
	if (geo_config) {
		dprintf(2, "gstrun: SECOND STREAM: wanted, but GEO_CONFIG names a configuration: that one is used as it is\n");
		second_have = 1;
		return;
	}
	fd = open(GEO_CONFIG_PATH, 0, 0);
	n = fd < 0 ? -1 : read(fd, in, SECOND_CONFIG_MAX);
	if (fd >= 0)
		close(fd);
	if (n <= 0 || n >= SECOND_CONFIG_MAX) {
		dprintf(2, "gstrun: SECOND STREAM: Amazon's configuration could not be read (%d): none\n", n);
		return;
	}
	in[n] = 0;
	/* our two objects go in front of the analysis pre-processor; the
	 * analysis output behind it changes its channel and its stream id */
	at = strstr(in, "\"nvppCH2\"");
	raw = at ? strstr(at, "\"raw0\"") : 0;
	channel = raw ? strstr(raw, "\"channel\": \"CH2\"") : 0;
	id = raw ? strstr(raw, "\"streamId\": 1,") : 0;
	if (!at || !raw || !channel || !id || channel - raw > 300 || id - raw > 300 || strstr(in, "avcencE2")) {
		dprintf(2, "gstrun: SECOND STREAM: Amazon's configuration is not as expected: none\n");
		return;
	}
	channel[14] = '3';	/* "channel": "CH2" */
	id[12] = '2';		/* "streamId": 1 */
	memcpy(out, in, at - in);
	memcpy(out + (at - in), second_objects, sizeof(second_objects) - 1);
	strcpy(out + (at - in) + sizeof(second_objects) - 1, at);
	state_write(SECOND_FILE, out);
	geo_config = SECOND_FILE;
	second_have = 1;
	dprintf(2, "gstrun: SECOND STREAM: the video chip is given Amazon's configuration with a second encoder (%s)\n",
		SECOND_FILE);
}

static void second_control(int fd, const char *what, unsigned int id, int value)
{
	struct v4l2_control c;

	c.id = id;
	c.value = value;
	dprintf(2, "gstrun: second stream: %s: control %08x set to %d (returned %d)\n", what, id, value,
		ioctl(fd, VIDIOC_S_CTRL, &c));
}

/* Once a tick. Returns 1 when the pipeline has to be built anew. */
static int follow_second(const char *dir, const char *device, int tick)
{
	static int started, size = -1, fps = -1, kbit = -1;
	int want_size, want_fps, want_kbit, fd;

	if (tick % TICKS)
		return 0;
	if ((setting_now(dir, "second-stream", 0, 1) == 1) != second_have) {
		dprintf(2, "gstrun: SECOND STREAM: switched %s: the pipeline is ended to be built anew\n",
			second_have ? "off" : "on");
		return 1;
	}
	if (!second_have || tick < SECOND_START_AFTER)
		return 0;
	want_size = setting_now(dir, "second-size", 360, 720) == 720 ? 720 : 360;
	want_fps = setting_now(dir, "second-frame-rate", 1, SECOND_FPS_MAX);
	if (want_fps < 0)
		want_fps = SECOND_FPS_DEFAULT;
	want_kbit = setting_now(dir, "second-bitrate", SECOND_KBIT_MIN, SECOND_KBIT_MAX);
	if (want_kbit < 0)
		want_kbit = SECOND_KBIT_DEFAULT;
	if (started && want_size == size && want_fps == fps && want_kbit == kbit)
		return 0;
	fd = open(device, 2, 0);	/* read and write */
	if (fd < 0) {
		dprintf(2, "gstrun: cannot open %s for the second stream\n", device);
		return 0;
	}
	if (want_size != size)
		second_control(fd, want_size == 720 ? "1280 x 720" : "640 x 360", CTRL_SECOND_SIZE,
			       want_size == 720 ? 1280 << 16 | 720 : 640 << 16 | 360);
	if (want_fps != fps) {
		second_control(fd, "frames a second", CTRL_SECOND_INTERVAL, 10000000 / want_fps);
		second_control(fd, "key-frame distance", CTRL_SECOND_GOP, want_fps * SECOND_KEY_SECONDS);
	}
	if (want_kbit != kbit)
		second_control(fd, "bit rate", CTRL_SECOND_BITRATE, want_kbit * 1000);
	if (!started) {
		second_control(fd, "STARTED", CTRL_CHANNEL_START, 1);
		started = 1;
	}
	close(fd);
	size = want_size;
	fps = want_fps;
	kbit = want_kbit;
	return 0;
}

/* ---- motion zones ---- */
#define PICTURE_WIDTH 1920	/* as in the pipeline's description */
#define PICTURE_HEIGHT 1080
#define ZONES_MAX 4
#define PER_CENT 100

/* "left,top,width,height;..." in per cent into the detector's JSON in
 * pixels. Returns the number of zones, or -1 when the text is anything but
 * that: digits, commas and semicolons, every rectangle inside the picture. */
static int zones_json(const char *text, char *out, unsigned int size)
{
	unsigned int at = 0;
	int zones = 0;

	at += snprintf(out + at, size - at, "[");
	while (*text) {
		int v[4], i;

		if (zones >= ZONES_MAX)
			return -1;
		for (i = 0; i < 4; i++) {
			int digits = 0;

			for (v[i] = 0; *text >= '0' && *text <= '9' && digits < 3; text++, digits++)
				v[i] = v[i] * 10 + (*text - '0');
			if (!digits || *text != (i < 3 ? ',' : *text == ';' ? ';' : 0))
				return -1;
			if (*text)
				text++;
		}
		if (v[2] < 1 || v[3] < 1 || v[0] + v[2] > PER_CENT || v[1] + v[3] > PER_CENT)
			return -1;
		at += snprintf(out + at, size - at, "%s[%d,%d,%d,%d]", zones ? "," : "", v[0] * PICTURE_WIDTH / PER_CENT,
			       v[1] * PICTURE_HEIGHT / PER_CENT, v[2] * PICTURE_WIDTH / PER_CENT,
			       v[3] * PICTURE_HEIGHT / PER_CENT);
		if (at >= size - 2)
			return -1;
		zones++;
	}
	snprintf(out + at, size - at, "]");
	return zones;
}

static void follow_zones(GstElement *pipe, const char *dir)
{
	static char applied[96] = "?";
	char path[200], text[96], json[200];
	int fd, n = 0, zones;
	GstElement *e;

	snprintf(path, sizeof(path), "%s/motion-zones", dir);
	fd = open(path, 0, 0);
	if (fd >= 0) {
		n = read(fd, text, sizeof(text) - 1);
		close(fd);
	}
	if (n < 0)
		n = 0;
	while (n > 0 && (text[n - 1] == '\n' || text[n - 1] == '\r' || text[n - 1] == ' '))
		n--;
	text[n] = 0;
	if (!strcmp(text, applied))
		return;
	strcpy(applied, text);
	zones = zones_json(text, json, sizeof(json));
	if (zones < 0) {
		dprintf(2, "gstrun: the motion zones file is not as it should be: no zone is used\n");
		strcpy(json, "[]");
		zones = 0;
	}
	e = gst_bin_get_by_name(pipe, "Motion");
	if (!e)
		return;
	gst_util_set_object_arg(e, "zones", json);
	gst_object_unref(e);
	dprintf(2, "gstrun: motion is ignored in %d zone%s: %s\n", zones, zones == 1 ? "" : "s", json);
}

static void picture_state(const char *file, int tick)
{
	static int light = -1, failures;
	char text[80];

	/* With the motion detector running about one reading in ten fails (the
	 * night vision element sees the same): the last good one is kept
	 * until several in a row have failed. */
	if (tick % LIGHT_EVERY == 0 || (failures && failures < LIGHT_TRIES && tick % TICKS == 0)) {
		int sample = -1;

		if (chip() && gc6500_get_als_sample(chip(), &sample, 1) >= 0 && sample >= 0) {
			light = sample;
			failures = 0;
		} else if (++failures >= LIGHT_TRIES) {
			light = -1;
		}
	}
	if (tick % PICTURE_WRITE_EVERY == 0) {
		snprintf(text, sizeof(text), "night_state=%d\nlight=%d\n", night_state, light);
		state_write(file, text);
	}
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
#define GST_MESSAGE_ELEMENT (1 << 15)
#define SECOND 1000000000ULL

/* ---- sounds ----
 *
 * Amazon's sound detector (the element "audiodetect", Audio Analytic's
 * library) listens to the microphone's plain sound and knows five kinds,
 * each with a four-letter tag (/system/etc/audioanalytic/config.json). Which
 * of them it listens for is its property "sensors-enabled", a structure of
 * switches. It posts messages on the pipeline's bus,
 * "GstAudioDetectEvent, audioevent=(int)<a tag as a number>": first "PEND"
 * (something may be beginning), then the kind's own tag when it has begun,
 * and 0 when it is over (seen with a recording, and read in its code,
 * 30 Nov 2026; the 0 depends on the sound's time stamps and was not seen
 * with the recording, which has none).
 *
 * Here: the five settings are followed (files of 0 or 1 in the settings
 * directory), and what is heard goes into a state file like the motion
 * one: for each kind "<key>=0|1" (1 from its beginning until ten seconds
 * after its end) and "<key>_count=<n>" (how often it has begun since the
 * pipeline started). The stream script puts the detector into the pipeline
 * only when a kind is wanted; when the settings change, this program ends
 * with code 4 and the script builds the pipeline anew.
 */
#define SOUNDS 5
#define SOUND_HOLD (10 * TICKS)		/* a sound is held this long after its end */
#define SOUND_WRITE_EVERY (2 * TICKS)
#define SOUND_LONGEST (600 * TICKS)	/* without news a sound is taken to be over after this */
#define SOUND_SETTLE (20 * TICKS)	/* what is reported in the pipeline's first seconds is not counted */
#define TAG(a, b, c, d) ((unsigned int)(a) | (unsigned int)(b) << 8 | (unsigned int)(c) << 16 | (unsigned int)(d) << 24)
static const struct sound {
	const char *tag, *setting, *key;
} sounds[SOUNDS] = {
	{ "ANML", "sound-anomaly", "anomaly" },
	{ "BABY", "sound-baby-cry", "baby_cry" },
	{ "DOGB", "sound-dog-bark", "dog_bark" },
	{ "GLAS", "sound-glass-break", "glass_break" },
	{ "SMOK", "sound-smoke-alarm", "smoke_alarm" },
};
static int sound_now = -1;		/* the kind that is sounding, or -1 */
static int sound_for;			/* ticks since it began */
static int sound_age;			/* ticks since the pipeline started */
static int sound_hold[SOUNDS];		/* ticks it is still reported for */
static unsigned int sound_count[SOUNDS];
static int sound_changed;

static void sound_event(unsigned int tag)
{
	int i;

	if (tag == TAG('P', 'E', 'N', 'D'))	/* not yet a sound */
		return;
	if (sound_now >= 0) {		/* whatever was sounding is over */
		sound_hold[sound_now] = SOUND_HOLD;
		sound_now = -1;
		sound_changed = 1;
	}
	if (!tag) {
		dprintf(2, "gstrun: sound: over\n");
		return;
	}
	/* the "something unusual" detector answers to the microphone coming on
	 * (seen at every start, 30 Nov 2026) */
	if (sound_age < SOUND_SETTLE) {
		dprintf(2, "gstrun: sound: a report in the pipeline's first seconds is not counted\n");
		return;
	}
	for (i = 0; i < SOUNDS; i++)
		if (tag == TAG(sounds[i].tag[0], sounds[i].tag[1], sounds[i].tag[2], sounds[i].tag[3])) {
			sound_now = i;
			sound_for = 0;
			sound_count[i]++;
			sound_changed = 1;
			dprintf(2, "gstrun: sound: %s BEGAN\n", sounds[i].key);
			return;
		}
	dprintf(2, "gstrun: sound: a tag that is not known (%08x)\n", tag);
}

/* Which kinds are listened for is set ONCE, before the pipeline starts, and
 * never on a running one: the detector starts its sensors anew at every
 * change of the property, and doing that while its own thread is at work
 * on the sound crashed this program in two of three tries (30 Nov 2026,
 * with a recording fed in faster than time). So a change of the settings
 * ends the pipeline (follow_sounds), and it is built anew. */
static int sound_have, sound_applied[SOUNDS];

static void prepare_sounds(GstElement *pipe, const char *dir)
{
	GstElement *e = gst_bin_get_by_name(pipe, "Sound");
	char text[300], *p = text;
	int i;

	sound_have = e != 0;
	p += snprintf(p, 40, "sensors-enabled");
	for (i = 0; i < SOUNDS; i++) {
		sound_applied[i] = setting_now(dir, sounds[i].setting, 0, 1) == 1;
		p += snprintf(p, 40, ", %s=(boolean)%s", sounds[i].tag, sound_applied[i] ? "true" : "false");
	}
	if (!e) {
		dprintf(2, "gstrun: sound detector not in this pipeline\n");
		return;
	}
	gst_util_set_object_arg(e, "sensors-enabled", text);
	gst_object_unref(e);
	dprintf(2, "gstrun: sound detector found; it listens for: %s\n", text);
}

/* Once a tick. Returns 1 when the pipeline has to be built anew: the
 * settings are no longer what it was started with. */
static int follow_sounds(const char *dir, const char *state_file, int tick)
{
	static int since_write;
	char text[400], *p;
	int i, any = 0, differ = 0;

	if (tick % TICKS == 0) {
		for (i = 0; i < SOUNDS; i++) {
			int want = setting_now(dir, sounds[i].setting, 0, 1) == 1;

			any |= want;
			differ |= want != sound_applied[i];
		}
		if (sound_have ? differ : any) {
			dprintf(2, "gstrun: SOUNDS: the kinds of sound to listen for have changed: "
				   "the pipeline is ended to be built anew\n");
			return 1;
		}
	}
	if (!sound_have)
		return 0;
	if (sound_age < SOUND_SETTLE)
		sound_age++;
	if (sound_now >= 0 && ++sound_for >= SOUND_LONGEST) {
		dprintf(2, "gstrun: sound: nothing more was said about %s for ten minutes: taken to be over\n",
			sounds[sound_now].key);
		sound_event(0);
	}
	for (i = 0; i < SOUNDS; i++)
		if (sound_hold[i] > 0 && --sound_hold[i] == 0)
			sound_changed = 1;
	since_write++;
	if (sound_changed || since_write >= SOUND_WRITE_EVERY) {
		p = text;
		for (i = 0; i < SOUNDS; i++)
			p += snprintf(p, 70, "%s=%d\n%s_count=%u\n", sounds[i].key, sound_now == i || sound_hold[i] > 0,
				      sounds[i].key, sound_count[i]);
		state_write(state_file, text);
		sound_changed = 0;
		since_write = 0;
	}
	return 0;
}

/* ---- messages from elements ---- */
static void element_message(const GstStructure *st, const char *name)
{
	static int others;
	int tag = 0;
	char *text;

	if (!strcmp(name, "GstAudioDetectEvent") && gst_structure_get_int(st, "audioevent", &tag)) {
		sound_event((unsigned int)tag);
		return;
	}
	/* what other elements say (night vision reports its frame rate): the
	 * first few are written down, so that the log cannot grow from them */
	if (others >= 10)
		return;
	others++;
	text = gst_structure_to_string(st);
	dprintf(2, "gstrun: message: %s\n", text ? text : name);
	if (text)
		g_free(text);
}

/* One tick's waiting on the bus: 0 when the tick is over, or the message
 * that ends the pipeline (an error, or the end of the stream). One call for
 * all three kinds of message, because a filtered pop throws away every
 * message that is not of the kinds it was asked for. */
static GstMessage *bus_tick(GstBus *bus)
{
	long start[2] = { 0, 0 }, now[2];
	long long left = SECOND / TICKS;

	clock_gettime(1, start);
	for (;;) {
		GstMessage *m = gst_bus_timed_pop_filtered(bus, left, GST_MESSAGE_ERROR | GST_MESSAGE_EOS | GST_MESSAGE_ELEMENT);
		const GstStructure *st;
		const char *name;

		if (!m)
			return 0;
		st = gst_message_get_structure(m);
		name = st ? gst_structure_get_name(st) : 0;
		if (!name || !strcmp(name, "GstMessageError"))
			return m;
		element_message(st, name);
		gst_mini_object_unref(m);
		now[0] = now[1] = 0;
		clock_gettime(1, now);
		left = (long long)(SECOND / TICKS) - ((now[0] - start[0]) * 1000000000LL + (now[1] - start[1]));
		if (left <= 0)
			return 0;
	}
}

/* ---- "list": an element's properties ---- */
GstElement *gst_element_factory_make(const char *factory, const char *name);
void **g_object_class_list_properties(void *object_class, unsigned int *count);
const char *g_type_name(unsigned long type);
/* the start of a GParamSpec (32-bit) */
struct param_spec {
	void *g_class;
	const char *name;
	unsigned int flags;
	unsigned long value_type, owner_type;
	const char *nick, *blurb;
};

int gst_element_set_state(GstElement *element, int state);

static int list_properties(const char *factory, int ready)
{
	GstElement *e;
	struct param_spec **specs;
	unsigned int count = 0, i;

	gst_init(0, 0);
	e = gst_element_factory_make(factory, 0);
	if (!e) {
		dprintf(2, "gstrun: no element \"%s\"\n", factory);
		return 1;
	}
	specs = (struct param_spec **)g_object_class_list_properties(*(void **)e, &count);
	/* READY: some elements only know what they have once they are set up */
	if (ready)
		dprintf(1, "(set to READY: returned %d)\n", gst_element_set_state(e, 2));
	for (i = 0; i < count; i++) {
		dprintf(1, "%-28s %-12s %s%s  %s\n", specs[i]->name, g_type_name(specs[i]->value_type),
			specs[i]->flags & 1 ? "r" : "-", specs[i]->flags & 2 ? "w" : "-", specs[i]->blurb ? specs[i]->blurb : "");
		/* a structure's value, as text */
		if ((specs[i]->flags & 1) && !strcmp(g_type_name(specs[i]->value_type), "GstStructure")) {
			GstStructure *value = 0;
			char *text;

			g_object_get(e, specs[i]->name, &value, (char *)0);
			text = value ? gst_structure_to_string(value) : 0;
			dprintf(1, "    = %s\n", text ? text : "(none)");
			if (text)
				g_free(text);
			if (value)
				gst_structure_free(value);
		}
		/* a number's or a switch's value */
		if ((specs[i]->flags & 1) && (!strcmp(g_type_name(specs[i]->value_type), "gint") ||
					      !strcmp(g_type_name(specs[i]->value_type), "guint") ||
					      !strcmp(g_type_name(specs[i]->value_type), "gboolean"))) {
			int value = 0;

			g_object_get(e, specs[i]->name, &value, (char *)0);
			dprintf(1, "    = %d\n", value);
		}
	}
	if (ready)
		gst_element_set_state(e, 1);
	return 0;
}


int main(int argc, char **argv, char **envp)
{
	GError *err = 0;
	GstElement *pipe;
	GstBus *bus;
	int seconds, i, r, failed = 0, tick, motion = 0, private = 0, rebuild = 0;
	char applied[8] = "0";

	(void)envp;
	if (argc < 3) {
		dprintf(2, "usage: gstrun <seconds> \"<pipeline>\"\n");
		return 2;
	}
	if (!strcmp(argv[1], "list"))
		return list_properties(argv[2], argc > 3 && !strcmp(argv[3], "ready"));
	seconds = atoi(argv[1]);
	if (strstr(argv[2], "nightvision"))
		prepare_alscal();
	geo_config = getenv("GEO_CONFIG");
	if (geo_config && !geo_config[0])
		geo_config = 0;
	if (geo_config)
		dprintf(2, "gstrun: the video chip is given %s as its configuration\n", geo_config);
	if (argc >= 14)
		prepare_second(argv[10]);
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
	if (argc >= 14)
		prepare_sounds(pipe, argv[10]);
	r = gst_element_set_state(pipe, GST_STATE_PLAYING);
	dprintf(2, "gstrun: set PLAYING returned %d (0 is failure)\n", r);
	if (!r)
		return 1;
	for (tick = 0; seconds <= 0 || tick < seconds * TICKS; tick++) {
		GstMessage *m = bus_tick(bus);

		if (m) {
			char *dbg = 0;

			err = 0;
			/* (the end of the stream is a message without a structure) */
			if (gst_message_get_structure(m))
				gst_message_parse_error(m, &err, &dbg);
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
		if (argc >= 13) {
			if (tick % TICKS == 0) {
				if (setting_now(argv[10], "privacy", 1, 1) == 1) {
					private = 1;
					break;
				}
				follow_picture(argv[10], argv[11]);
				if (motion)
					follow_zones(pipe, argv[10]);
			}
			if (argc >= 14 && (follow_sounds(argv[10], argv[13], tick) ||
					   follow_second(argv[10], argv[11], tick))) {
				rebuild = 1;
				break;
			}
			if (argv[12][0] != '-')	/* "-": no picture state (a test beside the real pipeline) */
				picture_state(argv[12], tick);
		}
	}
	i = tick / TICKS;
	if (private) {
		/* while the chip still answers: it does not once the pipeline is gone */
		r = chip() ? gc6500_set_ir_led_power(chip(), 0) : -1;
		dprintf(2, "gstrun: PRIVACY: infrared LEDs off (returned %d); ending the pipeline\n", r);
	}
	r = gst_element_set_state(pipe, GST_STATE_NULL);
	dprintf(2, "gstrun: stopped after %d s, set NULL returned %d\n", i, r);
	return private ? 3 : rebuild ? 4 : failed;
}

#include "bionic_crt.h"
