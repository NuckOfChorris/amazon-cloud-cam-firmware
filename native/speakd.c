/*
 * speakd: lets the home network make the camera's speaker say something.
 * A very small web service, with the same user name and password as the
 * video stream:
 *
 *   speakd <port> <password file> <user id> [<speak program> [<settings dir>
 *          [<info file> [<stream port> [<stream state file> [<keyd's dir>
 *          [<update file> <updater's status file>
 *          [<wifi request file> <wifid's status file>
 *          [<motion state file> [<picture state file>
 *          [<key frame file> [<clips directory>
 *          [<watchd's status file> [<stream starts file>
 *          [<sound state file>]]]]]]]]]]]]]]]
 *
 *   GET  /info            {"id": "<twelve digits>", "name": "cloudcam-...",
 *                          "model": "PB04JL", "firmware": "bench14",
 *                          "rtsp_port": 8554, "api": 4}: which unit this is
 *                         (api 2: /status has viewers and status_light, and
 *                         /status-light and /identify exist; api 3: /update;
 *                         api 4: /status has ir_fixed and ir_level, and
 *                         /ir-fixed and /ir-level exist; api 5: /wifi;
 *                         api 6: /motion, /motion-sensitivity, and motion
 *                         in /status; api 7: the picture settings, /privacy,
 *                         /light, /light-colour, /health, /time, and night,
 *                         light_level and motion_level in /status; api 8:
 *                         /motion-zones, /snapshot; api 9: /record,
 *                         /record-space, /clips; api 10: /ssh, /watchdog,
 *                         ssh, ssh_button, button_pressed and watchdog in
 *                         /status, more in /health, and sound detection:
 *                         the five /sound-... settings, sound_... in
 *                         /status and sounds in /motion; api 11: the
 *                         second stream: /second-stream, /second-size,
 *                         /second-frame-rate, /second-bitrate, second_...
 *                         in /status, rtsp_second_path here; api 12:
 *                         /sound-advance, sound_advance in /status)
 *                         (id, name and firmware from the info file that the
 *                         Ethernet start-up script writes)
 *   POST /play            body: a WAV file (16-bit samples, one or two
 *                         channels, any rate, up to 8 MB). Plays it.
 *   POST /play?volume=40  the same, at this volume for this one sound
 *   POST /stop            stops what is playing
 *   GET  /status          {"playing": false, "speaker_volume": 60,
 *                          "mic_volume": 10, "night_vision": "auto",
 *                          "viewers": 0, "status_light": true,
 *                          "ir_fixed": false, "ir_level": 50,
 *                          "motion": false, "motion_sensitivity": 66,
 *                          "motion_level": 0, "night": false,
 *                          "light_level": 57, "flip": false,
 *                          "mirror": false, "bitrate": 3146,
 *                          "key_frame_distance": 30, "frame_rate": 30,
 *                          "privacy": false, "light": false,
 *                          "light_colour": "ffffff", "record": false,
 *                          "record_space": 200, "ssh": true,
 *                          "ssh_button": false, "button_pressed": false,
 *                          "watchdog": true}
 *                         viewers: how many clients are taking the stream
 *                         motion: null when the detector is not running
 *                         night: whether the picture is in night vision now
 *                         (null when the pipeline is not running)
 *                         light_level: the light sensor, lux (null without
 *                         a reading)
 *                         ssh: the setting below. ssh_button: maintenance
 *                         access is on for an hour because the button was
 *                         pressed three times. button_pressed: the button
 *                         was pressed in the last five minutes (the updater
 *                         then accepts an older image, native/otad.c)
 *   GET  /flip, /mirror   on or off        the picture upside down, left to right
 *   GET  /bitrate         3146             kbit/s, 200 to 8000
 *   GET  /key-frame-distance   30          frames, 5 to 300
 *   GET  /frame-rate      30               a second, 1 to 30 (night vision
 *                                          lowers the sensor's rate in the
 *                                          dark by itself, whatever this says)
 *   GET  /motion-zones    0,0,100,20;60,50,40,50     parts of the picture in
 *                         which motion is ignored: up to four rectangles,
 *                         each left,top,width,height in per cent of the
 *                         picture, separated by ";". Empty: none
 *   PUT  /motion-zones    body: the same; an empty body takes them all away
 *   GET  /snapshot        the stream's latest key frame as a small H.264
 *                         file (video/h264; parameter sets and one frame): a
 *                         still picture, at most a few seconds old, without
 *                         opening the stream. Any H.264 decoder makes a
 *                         picture of it (ffmpeg -i snapshot.h264 still.jpg).
 *                         503 while there is no picture, 409 with privacy on
 *   GET  /record          off              on: while something moves, the
 *                         picture is also written to a clip on the camera
 *                         (native/rtspserve.c: from the key frame before
 *                         the movement until ten seconds after it, two
 *                         minutes a clip at most, no sound)
 *   GET  /record-space    200              megabytes the clips may take, 20
 *                         to 400; the oldest are deleted to make room
 *   GET  /clips           {"clips": [{"name": "1796000000-360-12000",
 *                          "bytes": 1500000}, ...], "used": 1500000,
 *                          "space": 200, "record": true}
 *                         a clip's name: seconds since 1970 at its start,
 *                         frames, milliseconds long
 *   GET  /clips/<name>    the clip: H.264 with start codes (video/h264).
 *                         "ffmpeg -r <frames a second> -i clip.h264 -c copy
 *                         clip.mp4" makes a file every player takes
 *   DELETE /clips/<name>  deletes it
 *   GET  /privacy         off              on: no picture, no microphone. The
 *                         stream's pipeline is ended and not started again,
 *                         the stream's port is closed, the light is steady
 *                         red. The speaker and this service go on working.
 *                         An update is refused meanwhile (409).
 *   GET  /light           off              the front light as a lamp
 *   GET  /ssh             on               maintenance access: the SSH server
 *                         for root (key login only) runs. Off: it is ended
 *                         with its sessions, and runs only for an hour after
 *                         three presses of the button (native/ssh-init.sh,
 *                         native/keyd.c)
 *   GET  /watchdog        on               the camera starts Wi-Fi, this
 *                         service or itself again when the network, this
 *                         service or the picture stays away (native/watchd.c)
 *   GET  /sound-advance   90               milliseconds, 0 to 500, by which the
 *                         stream's sound is marked earlier than the video
 *                         chip marks it (the chip marks it about a tenth of
 *                         a second late against the picture). Followed
 *                         within a second (native/rtspserve.c)
 *   GET  /second-stream   off              on: the video chip encodes the
 *                         picture a second time, small, and the stream
 *                         server offers it at rtsp://<camera>:<port>/sub
 *                         (the path is "rtsp_second_path" in /info) with the
 *                         same sound: for a detector or a dashboard that
 *                         does not want 1080p. Switching it on or off
 *                         restarts the stream (about ten seconds)
 *   GET  /second-size     640x360          or 1280x720
 *   GET  /second-frame-rate   5            a second, 1 to 15
 *   GET  /second-bitrate  300              kbit/s, 100 to 2000
 *                         These three are followed while it runs (native/gstrun.c)
 *   GET  /sound-baby-cry, /sound-dog-bark, /sound-glass-break,
 *        /sound-smoke-alarm, /sound-anomaly
 *                         off              on: Amazon's sound detector (it
 *                         is on the camera: Audio Analytic's) listens for
 *                         this kind of sound. "anomaly" is its "something
 *                         unusual" detector. With all five off the detector
 *                         is not in the stream's pipeline at all. Every
 *                         change of one of the five makes the stream start
 *                         again (about ten seconds without picture)
 *   PUT  each of these    body: on or off, or the number. Followed within
 *                         a second or two (native/gstrun.c, native/ledd.c)
 *   GET  /light-colour    ffffff
 *   PUT  /light-colour    body: six hexadecimal digits, red green blue. The
 *                         brightness is in them: 400000 is a dim red
 *   GET  /health          {"uptime": 86400, "time": 1796000000,
 *                          "temperature": 57.0, "memory_free": 41000,
 *                          "tmp_used": 3, "clock_settable": true,
 *                          "slot": "a", "stream_starts": 1,
 *                          "network": "up", "picture": "up",
 *                          "storage": "up" (from release 1.6: does the
 *                          eMMC still answer a read, see native/watchd.c),
 *                          "storage_written": 5123 (from release 1.7: kB
 *                          written to the eMMC since the start),
 *                          "storage_life_used": null (per cent of the
 *                          chip's life used, by the chip's own estimate;
 *                          null when the chip gives none: only eMMC of
 *                          version 5.0 and later do, and the test unit's is
 *                          4.5),
 *                          "storage_free": 459000, "storage_size": 499000
 *                          (from release 1.8: kB free for our files and kB
 *                          in all on the partition that holds the settings
 *                          and the clips; null when it cannot be asked),
 *                          "wifi_restarts": 0, "service_restarts": 0,
 *                          "logs_trimmed": 0, "restarts_in_a_row": 0,
 *                          "watchdog_last": "nothing"}
 *                         uptime in seconds, time in seconds since 1970 by
 *                         the camera's clock, temperature in degrees Celsius
 *                         (the hotter of the board's two sensors),
 *                         memory_free in kB (free, buffers and cache),
 *                         tmp_used: per cent of the RAM disk in use.
 *                         slot: the image slot that is running.
 *                         stream_starts: how often the stream's pipeline was
 *                         started since the camera was (1 is a quiet life;
 *                         privacy off counts as a start). The rest is what
 *                         watchd has seen and done (native/watchd.c):
 *                         network up, down or unused (no Wi-Fi network is
 *                         stored), picture up, down or private, how often
 *                         it started Wi-Fi and this service again and cut
 *                         a log back since the camera started, how many
 *                         times in a row it has restarted the camera, and
 *                         the last thing it did. null where watchd says
 *                         nothing
 *   PUT  /time            body: seconds since 1970. Sets the camera's clock,
 *                         which starts in the past after every restart
 *   GET  /status-light    on
 *   PUT  /status-light    body: on or off. Off: the light stays dark while
 *                         the stream is in use (a fault still flashes)
 *   POST /identify        the light flashes white for ten seconds
 *   POST /update          body: a signed update file (tools/update_sign.py),
 *                         up to 12 MB. It is only put down for the updater
 *                         (native/otad.c, root), which checks the owner's
 *                         signature, writes the image to the slot that is
 *                         not running and restarts the camera. 202 means
 *                         "received", not "installed": ask GET /update.
 *   GET  /update          {"state": "idle", "detail": "", "name": "",
 *                          "seq": 0, "last_name": "bench19",
 *                          "last_slot": "b", "last_result": "installed"}
 *                         state: idle, checking, writing, restarting,
 *                         refused or failed (detail says why). seq: how
 *                         many update files the updater has taken up since
 *                         it started; whoever sent one waits for this to
 *                         change before believing the state. last_*: the
 *                         last update that was installed and what became of
 *                         it: installed, trial (started, not yet confirmed)
 *                         or not-running (the camera went back to the image
 *                         before it).
 *
 * Giving the camera its login ("claiming"), the only requests without one:
 *   GET  /claim           {"unclaimed": true, "window": false, "key": "<64 hex>"}
 *                         unclaimed: the camera has no login. window: the
 *                         button was pressed in the last five minutes, so a
 *                         claim is accepted now. key: our public key for it.
 *   POST /claim           body, three lines of hexadecimal: the sender's
 *                         public key (32 bytes), a nonce (24 bytes), and
 *                         "<user name>\n<password>" encrypted to our key
 *                         (NaCl crypto_box: X25519, XSalsa20, Poly1305).
 *                         Refused unless unclaimed and the window is open.
 *   The new login never travels in the clear, so somebody listening on the
 *   network does not learn it. This does not protect against somebody who
 *   can alter traffic on the network during those five minutes. speakd
 *   cannot install a login itself: it hands "user:hash" to keyd (root,
 *   native/keyd.c), which checks the button's five minutes on its own.
 *   GET  /speaker-volume  60
 *   PUT  /speaker-volume  body: a number 0 to 100; used from the next sound on
 *   GET  /mic-volume      10
 *   PUT  /mic-volume      body: a number 0 to 12 (3 dB a step); set at once
 *   GET  /night-vision    auto
 *   PUT  /night-vision    body: auto, day or night; followed within a second
 *   GET  /wifi            {"state": "completed", "current": 0,
 *                          "address": "192.0.2.7", "signal": -58,
 *                          "networks": ["686f6d65"], "max": 4,
 *                          "country": "NZ", "seq": 1, "result": "stored",
 *                          "key": "<64 hex>"}
 *                         The Wi-Fi networks the camera remembers (their
 *                         names in hexadecimal, preferred first; never
 *                         their keys), which of them it is connected to
 *                         (null: none), and how wpa_supplicant is ("off":
 *                         Wi-Fi is not running). seq and result: requests
 *                         handled, and what became of the last. key: our
 *                         public key for POST /wifi.
 *   POST /wifi            body, three lines of hexadecimal, as for /claim:
 *                         the sender's public key, a nonce, and one of
 *                           "add\n<seq>\n<name, hex>\n<WPA2 key, 64 hex>[\n<country>]"
 *                           "remove\n<seq>\n<name, hex>"
 *                         encrypted to our key. <seq> is the number GET
 *                         /wifi gave: a request made for an earlier state
 *                         of the list (or caught on the network and sent
 *                         again) gets 409. The WPA2 key is PBKDF2 of the
 *                         password and the name, worked out by the sender:
 *                         the password never comes here. The request is
 *                         handed to wifid (root, native/wifid.c); 202 means
 *                         "received": ask GET /wifi until seq changes. 409
 *                         also while an earlier request is still waiting.
 *   GET  /motion          {"motion": true, "count": 7, "level": 40,
 *                          "sensitivity": 66, "sounds": {"baby_cry":
 *                          {"heard": false, "count": 0}, ...}}
 *                         A small answer for asking often. motion: whether
 *                         something moves in the picture (held for ten
 *                         seconds after the last movement); null when the
 *                         detector is not running. count: how often motion
 *                         has started since the stream did, so that nobody
 *                         who asks now and then misses one. level: how
 *                         much, 0 to about 250, the highest of the last two
 *                         seconds. The detector is Amazon's own, fed by the
 *                         video chip's analysis of each frame; gstrun
 *                         reports it (native/gstrun.c).
 *                         sounds: for each kind of sound that is listened
 *                         for, whether it is heard (held for ten seconds
 *                         after its end) and how often it has begun since
 *                         the stream did; null when the sound detector is
 *                         not running (all five settings off, or no
 *                         pipeline)
 *   GET  /motion-sensitivity   66
 *   PUT  /motion-sensitivity   body: a number 0 to 100 (0 off, 33 low, 66
 *                         medium, 100 high); followed within a second
 *   GET  /ir-fixed        off
 *   PUT  /ir-fixed        body: on or off. Off: the infrared LEDs are as
 *                         bright as Amazon's night vision makes them (it
 *                         steps them by itself). On: they are held at
 *                         /ir-level whenever it is night.
 *   GET  /ir-level        50
 *   PUT  /ir-level        body: a number 0 to 100 (per cent; 0 is off),
 *                         used while /ir-fixed is on; followed within a
 *                         second (native/gstrun.c does it)
 *
 * The settings are kept in files of the settings directory and so
 * outlast a restart. The speaker volume is read by speak. The microphone
 * volume is also set here, straight on the video chip's sound card, and by
 * the stream script whenever the pipeline starts. The day/night choice is a
 * number in a file that gstrun looks at every second and hands to Amazon's
 * night vision element (0 automatic, 1 day, 2 night).
 *
 * How it is kept safe:
 *   - HTTP Digest login (native/common.h) on every request; the password
 *     file is the stream's (written by tools/stream_password.py). No file:
 *     nobody gets in.
 *   - only clients on one of the camera's own local networks
 *   - it opens its port and reads the password file as root, then becomes
 *     the given unprivileged user (groups "inet" and "audio") before it reads
 *     anything from a client
 *   - one request per connection, 4 kB of headers at most (all of them
 *     within ten seconds), 8 MB of sound at most, time limits on everything
 *     read; the address a login was made for must be the one asked for
 *   - an update is never looked into or installed here: the login gets a
 *     file as far as the updater's door and no further
 *
 * The playing itself is done by the "speak" program (native/speak.c), which
 * gets the WAV file on its standard input; one sound at a time (409 while
 * one is playing).
 *
 * Static, glibc; shares native/common.h with rtspserve. Build: native/build.sh.
 */
#include <netinet/tcp.h>
#include <signal.h>
#include <stdarg.h>
#include <dirent.h>
#include <linux/capability.h>
#include <sys/prctl.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>

#include "api-level.h"
#include "common.h"
#include "sound.h"
#include "third-party/tweetnacl/tweetnacl.h"

#define HEADMAX 4096
#define BODYMAX (8 * 1024 * 1024)
#define NONCE_LIFE_S 300
#define IR_LEVEL_DEFAULT 50	/* what Amazon's night vision sets when it goes to night */
#define MOTION_SENSITIVITY_DEFAULT 66	/* as in native/gstrun.c */
#define MOTION_STALE_S 8	/* gstrun writes the motion file every two seconds */
#define UPDATE_MIN (1L << 20)	/* no image is smaller */
#define UPDATE_MAX (12L * 1024 * 1024 + 4096)	/* the largest image the bootloader starts, and the update file's header */
#define HEAD_SECONDS 10		/* for all of a request's headers */
#define DRAIN_SECONDS 3		/* for a body that is only thrown away */
#define UPDATE_SECONDS 180

static char secret[33];
static const char *speak_path = "/bench/speak";
static const char *settings_dir = "/data/bench/settings";
static const char *info_path = "/tmp/unit.info";
static const char *state_path = "/tmp/state/stream";	/* written by rtspserve */
static const char *keyd_dir = "/tmp/keyd";	/* keyd's flags: unclaimed, window */
static const char *update_file;	/* where an update is put down for otad, or NULL */
static const char *update_status;	/* otad's status file */
static const char *wifi_request;	/* where a request is put down for wifid, or NULL */
static const char *wifi_status;	/* wifid's status file */
static const char *motion_path = "/tmp/motion/state";	/* written by gstrun, in a directory of root's */
static const char *picture_path = "/tmp/motion/picture";	/* written by gstrun, beside it */
static const char *keyframe_path = "/tmp/state/keyframe";	/* written by rtspserve */
static const char *clips_dir = "/data/bench/clips";	/* rtspserve's clips of motion */
static const char *watch_status;	/* watchd's status file, or NULL */
static const char *starts_path;	/* how often the pipeline was started (the stream script), or NULL */
static const char *sound_path;	/* written by gstrun beside the motion state, or NULL */
#define SOUND_STALE_S 8		/* gstrun writes the sound file every two seconds */
/* the kinds of sound, as in native/gstrun.c: the setting's file, and the name in answers */
static const struct sound_kind {
	const char *file, *key;
} sound_kinds[] = {
	{ "sound-baby-cry", "baby_cry" },     { "sound-dog-bark", "dog_bark" },
	{ "sound-glass-break", "glass_break" }, { "sound-smoke-alarm", "smoke_alarm" },
	{ "sound-anomaly", "anomaly" },
};
#define SOUND_KINDS (sizeof(sound_kinds) / sizeof(sound_kinds[0]))
#define CLIPS_LIST_MAX 1000	/* clips in one answer */
#define CLIP_STEM_MAX 32	/* "<ten digits>-<frames>-<milliseconds>" */
#define CLIP_SEND_SECONDS 20	/* a download that does not move for this long is given up */
#define KEYFRAME_STALE_S 10	/* rtspserve writes it every two seconds while there is a picture */
#define KEYFRAME_MAX (1024 * 1024)
static int clock_ours;		/* this process may set the camera's clock */
#define PICTURE_STALE_S 8	/* gstrun writes the picture file every two seconds */
#define NIGHT_FIRST 2		/* the night vision element's night states, as in native/gstrun.c */
#define NIGHT_LAST 7
#define LIGHT_COLOUR_DEFAULT 0xffffff
#define LIGHT_COLOUR_MAX 0xffffff
/* The clock: nothing before the year this was written is believed, and
 * nothing near the end of a 32-bit time. */
#define TIME_MIN 1767225600L	/* 1 Jan 2026, 00:00 UTC */
#define TIME_MAX 2145916800L	/* 1 Jan 2038 */
#define ZONES_MAX 4		/* as in native/gstrun.c */
#define ZONES_TEXT_MAX 64	/* four of "100,100,100,100" and their separators, and room */
#define THERMAL_ZONES 2
#define THERMAL_PATH "/sys/class/thermal/thermal_zone%d/temp"	/* thousandths of a degree */

/* The settings that are a number or a switch and need nothing done here but
 * storing: somebody else follows the file (native/gstrun.c the picture ones
 * and "privacy", native/ledd.c "light"). */
static const struct setting {
	const char *path, *file;
	int min, max, fallback, is_switch;
} settings[] = {
	{ "/flip", "flip", 0, 1, 0, 1 },
	{ "/mirror", "mirror", 0, 1, 0, 1 },
	{ "/bitrate", "bitrate", 200, 8000, 3146, 0 },	/* kbit/s; the chip starts at 3,145,728 bit/s */
	{ "/key-frame-distance", "key-frame-distance", 5, 300, 30, 0 },
	{ "/frame-rate", "frame-rate", 1, 30, 30, 0 },
	{ "/privacy", "privacy", 0, 1, 0, 1 },
	{ "/light", "light", 0, 1, 0, 1 },
	{ "/record", "record", 0, 1, 0, 1 },		/* followed by native/rtspserve.c */
	{ "/record-space", "record-space", 20, 400, 200, 0 },	/* megabytes for its clips */
	{ "/sound-baby-cry", "sound-baby-cry", 0, 1, 0, 1 },	/* the five: followed by native/gstrun.c */
	{ "/sound-dog-bark", "sound-dog-bark", 0, 1, 0, 1 },
	{ "/sound-glass-break", "sound-glass-break", 0, 1, 0, 1 },
	{ "/sound-smoke-alarm", "sound-smoke-alarm", 0, 1, 0, 1 },
	{ "/sound-anomaly", "sound-anomaly", 0, 1, 0, 1 },
	{ "/ssh", "ssh", 0, 1, 1, 1 },			/* followed by native/ssh-init.sh */
	{ "/sound-advance", "sound-advance", 0, 500, 90, 0 },	/* milliseconds; followed by native/rtspserve.c */
	{ "/second-stream", "second-stream", 0, 1, 0, 1 },	/* the three: followed by native/gstrun.c */
	{ "/second-frame-rate", "second-frame-rate", 1, 15, 5, 0 },
	{ "/second-bitrate", "second-bitrate", 100, 2000, 300, 0 },	/* kbit/s */
	{ "/watchdog", "watchdog", 0, 1, 1, 1 },	/* followed by native/watchd.c */
};
#define SETTINGS (sizeof(settings) / sizeof(settings[0]))
static unsigned char box_pk[32], box_sk[32];	/* made at every start, for /claim */
static int claim_failures;

#define CLAIM_BODY_MAX 1024
#define CLAIM_USER_MAX 32
#define CLAIM_PASS_MIN 8
#define CLAIM_PASS_MAX 128
#define CLAIM_FAILURES_MAX 10
#define WIFI_BODY_MAX 700
#define WIFI_PLAIN_MAX 176	/* "add", a number, a name, a key and a country, with their line ends */
#define WIFI_NETWORKS_MAX 4
static int rtsp_port = 8554;
static pid_t player;		/* the process group that is playing, or 0 */

/* A nonce is "<seconds, hex>-<MD5 of seconds and our secret>": it can be
 * checked later without keeping a list. */
static void make_nonce(char *nonce)
{
	char text[80], hex[33];
	long s = now_ms() / 1000;

	snprintf(text, sizeof(text), "%lx:%s", s, secret);
	md5_hex(text, hex);
	sprintf(nonce, "%lx-%s", s, hex);
}

static int nonce_fresh(const char *nonce)
{
	char text[80], hex[33], *end;
	long s = strtol(nonce, &end, 16), now = now_ms() / 1000;

	if (*end != '-' || s > now || now - s > NONCE_LIFE_S)
		return 0;
	snprintf(text, sizeof(text), "%lx:%s", s, secret);
	md5_hex(text, hex);
	return !strcmp(end + 1, hex);
}

static void respond(int fd, const char *status, const char *extra, const char *fmt, ...)
{
	char body[900], head[1300];
	va_list ap;
	int n;

	va_start(ap, fmt);
	vsnprintf(body, sizeof(body), fmt, ap);
	va_end(ap);
	n = snprintf(head, sizeof(head),
		     "HTTP/1.1 %s\r\nServer: speakd\r\n%sContent-Type: application/json\r\n"
		     "Content-Length: %d\r\nConnection: close\r\n\r\n%s",
		     status, extra, (int)strlen(body), body);
	if (n > 0 && n < (int)sizeof(head))
		send_all(fd, (unsigned char *)head, n);
}

/* Up to n bytes within the time given; returns how many came. */
static long read_body(int fd, unsigned char *buf, long n, int seconds)
{
	unsigned char scratch[4096];	/* for a body that is only thrown away (buf is NULL) */
	long got = 0;
	long long deadline = now_ms() + seconds * 1000L;

	while (got < n && now_ms() < deadline) {
		long want = n - got;
		ssize_t r;

		if (!buf && want > (long)sizeof(scratch))
			want = sizeof(scratch);
		r = recv(fd, buf ? buf + got : scratch, want, 0);
		if (r < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK))
			continue;
		if (r <= 0)
			break;
		got += r;
	}
	return got;
}

/* A setting: a number, 0 to max, in a file of the settings directory. */
static int read_setting(const char *name, int fallback, int max)
{
	char path[200];
	int v = fallback;
	FILE *f;

	snprintf(path, sizeof(path), "%s/%s", settings_dir, name);
	f = fopen(path, "r");
	if (f) {
		if (fscanf(f, "%d", &v) != 1 || v < 0 || v > max)
			v = fallback;
		fclose(f);
	}
	return v;
}

static int write_setting(const char *name, int v)
{
	char path[200], tmp[210];
	FILE *f;

	snprintf(path, sizeof(path), "%s/%s", settings_dir, name);
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	f = fopen(tmp, "w");
	if (!f)
		return -1;
	fprintf(f, "%d\n", v);
	if (fclose(f) || rename(tmp, path))
		return -1;
	return 0;
}

/* Motion zones: up to four rectangles in which the detector is to see
 * nothing, as "left,top,width,height" in per cent of the picture, separated
 * by ";". Returns the number of zones and writes the text again in one
 * agreed form (no spaces, no leading zeros) into out; -1 for anything else. */
static int zones_text(const char *text, char *out, size_t outsz)
{
	size_t at = 0;
	int zones = 0;

	out[0] = 0;
	while (isspace((unsigned char)*text))
		text++;
	while (*text) {
		long v[4];
		int i;

		if (zones >= ZONES_MAX)
			return -1;
		for (i = 0; i < 4; i++) {
			char *end;

			if (!isdigit((unsigned char)*text))
				return -1;
			v[i] = strtol(text, &end, 10);
			if (end - text > 3 || v[i] > 100)
				return -1;
			text = end;
			if (i < 3 && *text++ != ',')
				return -1;
		}
		if (v[2] < 1 || v[3] < 1 || v[0] + v[2] > 100 || v[1] + v[3] > 100)
			return -1;
		at += snprintf(out + at, outsz - at, "%s%ld,%ld,%ld,%ld", zones ? ";" : "", v[0], v[1], v[2], v[3]);
		if (at >= outsz)
			return -1;
		zones++;
		if (*text == ';' && isdigit((unsigned char)text[1]))
			text++;
		else
			break;
	}
	while (isspace((unsigned char)*text))
		text++;
	return *text ? -1 : zones;
}

/* The stored zones in that form; empty when there are none or the file is
 * not as it should be. */
static void read_zones(char *out, size_t outsz)
{
	char path[200], text[ZONES_TEXT_MAX + 2] = "";
	FILE *f;
	size_t n;

	snprintf(path, sizeof(path), "%s/motion-zones", settings_dir);
	f = fopen(path, "r");
	if (f) {
		n = fread(text, 1, sizeof(text) - 1, f);
		text[n] = 0;
		fclose(f);
	}
	if (zones_text(text, out, outsz) < 0)
		out[0] = 0;
}

static int write_zones(const char *text)
{
	char path[200], tmp[210];
	FILE *f;

	snprintf(path, sizeof(path), "%s/motion-zones", settings_dir);
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	f = fopen(tmp, "w");
	if (!f)
		return -1;
	fprintf(f, "%s\n", text);
	if (fclose(f) || rename(tmp, path))
		return -1;
	return 0;
}

/* One of the table's settings as it stands. */
static int setting_value(const char *file)
{
	size_t i;
	int v;

	for (i = 0; i < SETTINGS; i++)
		if (!strcmp(settings[i].file, file)) {
			v = read_setting(file, settings[i].fallback, settings[i].max);
			return v < settings[i].min ? settings[i].fallback : v;
		}
	return 0;
}

static int read_volume(void)
{
	return read_setting("speaker-volume", 60, 100);
}

static int write_volume(int v)
{
	return write_setting("speaker-volume", v);
}

static const char *const night_names[3] = { "auto", "day", "night" };
/* The second stream's two sizes; the setting "second-size" holds the lines. */
#define SECOND_PATH "/sub"		/* as in native/rtspserve.c */
#define SECOND_SMALL 360
#define SECOND_LARGE 720
#define SECOND_SMALL_NAME "640x360"
#define SECOND_LARGE_NAME "1280x720"

static const char *second_size(void)
{
	return read_setting("second-size", SECOND_SMALL, SECOND_LARGE) == SECOND_LARGE ? SECOND_LARGE_NAME :
										       SECOND_SMALL_NAME;
}

/* The microphone volume on the video chip's sound card. The card is only
 * there while the stream's pipeline runs; the stream script sets the stored
 * value itself each time it starts one. */
static void apply_mic_volume(int v)
{
	int fd = open("/dev/snd/controlC1", O_RDWR);

	if (fd < 0)
		return;
	if (set_control(fd, "Mic Capture Volume", v) < 0)
		perror("speakd: microphone volume");
	close(fd);
}

/* Is the body this one word (white space after it allowed)? */
static int word_is(const unsigned char *body, const char *word)
{
	size_t n = strlen(word);

	if (!body || strncmp((const char *)body, word, n))
		return 0;
	for (body += n; *body; body++)
		if (!isspace(*body))
			return 0;
	return 1;
}

/* The body as a number: digits only (seven at most), white space after them
 * allowed. Anything else: -1. */
static int number_is(const unsigned char *body)
{
	int n = 0, v = 0;

	if (!body)
		return -1;
	for (; isdigit(*body); body++, n++)
		v = n < 7 ? v * 10 + (*body - '0') : v;
	if (!n || n > 7)
		return -1;
	for (; *body; body++)
		if (!isspace(*body))
			return -1;
	return v;
}

/* One value of the info file (lines "key=value") into out; empty when the
 * file or the key is missing or the value holds anything but letters,
 * digits, '-' and '.'. */
static void info_value(const char *key, char *out, size_t outsz)
{
	FILE *f = fopen(info_path, "r");
	char line[128];
	size_t k = strlen(key), i;

	out[0] = 0;
	if (!f)
		return;
	while (fgets(line, sizeof(line), f)) {
		line[strcspn(line, "\r\n")] = 0;
		if (!strncmp(line, key, k) && line[k] == '=') {
			snprintf(out, outsz, "%s", line + k + 1);
			break;
		}
	}
	fclose(f);
	for (i = 0; out[i]; i++)
		if (!(isalnum((unsigned char)out[i]) || out[i] == '-' || out[i] == '.')) {
			out[0] = 0;
			break;
		}
}

/* How many viewers the stream program reports; 0 when it is not reporting
 * (its file is missing or has not been written for six seconds). */
static int viewers(void)
{
	struct stat st;
	char line[64];
	int n = 0;
	FILE *f;

	if (stat(state_path, &st) < 0 || time(NULL) - st.st_mtime > 6)
		return 0;
	f = fopen(state_path, "r");
	if (!f)
		return 0;
	while (fgets(line, sizeof(line), f))
		if (!strncmp(line, "clients=", 8))
			n = atoi(line + 8);
	fclose(f);
	return n < 0 ? 0 : n;
}

/* What gstrun's motion file says. Returns 1 or 0 for motion, -1 when the
 * detector is not running (no file, or one that has grown old). */
static int motion_now(int *count, int *level)
{
	const char *path = motion_path;
	char line[64];
	struct stat st;
	int on = 0;
	FILE *f;

	*count = *level = 0;
	if (stat(path, &st) < 0 || time(NULL) - st.st_mtime > MOTION_STALE_S)
		return -1;
	f = fopen(path, "r");
	if (!f)
		return -1;
	while (fgets(line, sizeof(line), f)) {
		if (!strncmp(line, "motion=", 7))
			on = atoi(line + 7) != 0;
		else if (!strncmp(line, "count=", 6))
			*count = atoi(line + 6);
		else if (!strncmp(line, "level=", 6))
			*level = atoi(line + 6);
	}
	fclose(f);
	if (*count < 0)
		*count = 0;
	if (*level < 0)
		*level = 0;
	return on;
}

/* What gstrun's sound file says, as the value of "sounds" in a JSON answer:
 * the kinds that are listened for, each with whether it is heard and how
 * often it has begun; "null" when the detector is not running (no file, or
 * one that has grown old, or privacy). */
static void sounds_now(char *out, size_t outsz)
{
	char text[600] = "", line[40], *v;
	struct stat st;
	size_t i, used = 0;
	ssize_t n;
	int fd, any = 0;

	snprintf(out, outsz, "null");
	if (!sound_path || setting_value("privacy"))
		return;
	fd = open(sound_path, O_RDONLY | O_NOFOLLOW);
	if (fd < 0)
		return;
	n = fstat(fd, &st) == 0 && time(NULL) - st.st_mtime <= SOUND_STALE_S ? read(fd, text + 1, sizeof(text) - 2) : -1;
	close(fd);
	if (n <= 0)
		return;
	text[0] = '\n';		/* so that every key can be looked for behind a line end */
	text[n + 1] = 0;
	used = snprintf(out, outsz, "{");
	for (i = 0; i < SOUND_KINDS && used < outsz - 80; i++) {
		int heard, count = 0;

		if (!setting_value(sound_kinds[i].file))
			continue;
		snprintf(line, sizeof(line), "\n%s=", sound_kinds[i].key);
		v = strstr(text, line);
		heard = v && v[strlen(line)] == '1';
		snprintf(line, sizeof(line), "\n%s_count=", sound_kinds[i].key);
		v = strstr(text, line);
		if (v)
			count = atoi(v + strlen(line));
		used += snprintf(out + used, outsz - used, "%s\"%s\": {\"heard\": %s, \"count\": %d}", any ? ", " : "",
				 sound_kinds[i].key, heard ? "true" : "false", count < 0 ? 0 : count);
		any = 1;
	}
	snprintf(out + used, outsz - used, "}");
}

/* What gstrun's picture file says: the night vision element's state and the
 * light sensor's reading in lux. Returns 0, or -1 when the pipeline is not
 * running (no file, or one that has grown old); *light is -1 without a
 * reading. */
static int picture_now(int *state, int *light)
{
	char line[64];
	struct stat st;
	FILE *f;

	*state = *light = -1;
	if (stat(picture_path, &st) < 0 || time(NULL) - st.st_mtime > PICTURE_STALE_S)
		return -1;
	f = fopen(picture_path, "r");
	if (!f)
		return -1;
	while (fgets(line, sizeof(line), f)) {
		if (!strncmp(line, "night_state=", 12))
			*state = atoi(line + 12);
		else if (!strncmp(line, "light=", 6))
			*light = atoi(line + 6);
	}
	fclose(f);
	return *state < 0 ? -1 : 0;
}

/* The first number in a small file of the system's, or -1. */
static long number_in(const char *path)
{
	FILE *f = fopen(path, "r");
	long v = -1;

	if (f) {
		if (fscanf(f, "%ld", &v) != 1)
			v = -1;
		fclose(f);
	}
	return v;
}

/* A clip's name without its ending: <digits>-<digits>-<digits>. */
static int clip_stem(const char *name, size_t n)
{
	size_t i = 0;
	int part, digits;

	if (!n || n > CLIP_STEM_MAX)
		return 0;
	for (part = 0; part < 3; part++) {
		for (digits = 0; i < n && isdigit((unsigned char)name[i]); i++)
			digits++;
		if (!digits || digits > 10)
			return 0;
		if (part < 2 && (i >= n || name[i++] != '-'))
			return 0;
	}
	return i == n;
}

/* GET /clips: the clips of motion that rtspserve has recorded. */
static void clips_list(int fd)
{
	size_t cap = 256 + CLIPS_LIST_MAX * (CLIP_STEM_MAX + 40), at;
	char *text = malloc(cap), head[160], path[300];
	long long used = 0;
	struct dirent *e;
	int count = 0, h;
	DIR *d;

	if (!text) {
		respond(fd, "500 Internal Server Error", "", "{\"error\": \"no memory\"}\n");
		return;
	}
	at = snprintf(text, cap, "{\"clips\": [");
	d = opendir(clips_dir);
	while (d && (e = readdir(d)) != NULL) {
		size_t n = strlen(e->d_name);
		struct stat st;

		if (n < 6 || strcmp(e->d_name + n - 5, ".h264") || !clip_stem(e->d_name, n - 5))
			continue;
		snprintf(path, sizeof(path), "%s/%s", clips_dir, e->d_name);
		if (lstat(path, &st) < 0 || !S_ISREG(st.st_mode))
			continue;
		used += st.st_size;
		if (count < CLIPS_LIST_MAX) {
			at += snprintf(text + at, cap - at, "%s{\"name\": \"%.*s\", \"bytes\": %ld}", count ? ", " : "",
				       (int)(n - 5), e->d_name, (long)st.st_size);
			count++;
		}
	}
	if (d)
		closedir(d);
	at += snprintf(text + at, cap - at, "], \"used\": %lld, \"space\": %d, \"record\": %s}\n", used,
		       setting_value("record-space"), setting_value("record") ? "true" : "false");
	h = snprintf(head, sizeof(head),
		     "HTTP/1.1 200 OK\r\nServer: speakd\r\nContent-Type: application/json\r\nContent-Length: %lu\r\n"
		     "Connection: close\r\n\r\n", (unsigned long)at);
	if (send_all(fd, (unsigned char *)head, h) == 0)
		send_all(fd, (unsigned char *)text, at);
	free(text);
}

/* GET /clips/<name>: one clip, as it lies on the camera (H.264 with start
 * codes). A clip can be tens of megabytes, and this service does one thing
 * at a time: so a child of a child sends it (its parent leaves at once and
 * is collected here, the sender is init's to collect), and the service is
 * free for the next request. */
static void clip_send(int fd, const char *stem)
{
	char path[300], head[200];
	struct stat st;
	pid_t pid;
	int file;

	snprintf(path, sizeof(path), "%s/%s.h264", clips_dir, stem);
	file = open(path, O_RDONLY | O_NOFOLLOW);
	if (file < 0 || fstat(file, &st) < 0 || !S_ISREG(st.st_mode)) {
		if (file >= 0)
			close(file);
		respond(fd, "404 Not Found", "", "{\"error\": \"no such clip\"}\n");
		return;
	}
	pid = fork();
	if (pid == 0) {
		if (fork() == 0) {
			static unsigned char part[64 * 1024];
			struct timeval tv = { CLIP_SEND_SECONDS, 0 };
			ssize_t n;
			int h = snprintf(head, sizeof(head),
					 "HTTP/1.1 200 OK\r\nServer: speakd\r\nContent-Type: video/h264\r\n"
					 "Content-Length: %lld\r\nConnection: close\r\n\r\n", (long long)st.st_size);

			setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
			if (send_all(fd, (unsigned char *)head, h) == 0)
				while ((n = read(file, part, sizeof(part))) > 0)
					if (send_all(fd, part, n) != 0)
						break;
		}
		_exit(0);
	}
	close(file);
	if (pid > 0)
		waitpid(pid, NULL, 0);
	else
		respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not start the sender\"}\n");
}

/* GET /snapshot: the latest key frame of the stream, as rtspserve keeps it:
 * a small H.264 file that any decoder turns into one picture. */
static void snapshot(int fd)
{
	static unsigned char frame[KEYFRAME_MAX];
	char head[200];
	struct stat st;
	ssize_t n = -1;
	int file, h;

	if (setting_value("privacy")) {
		respond(fd, "409 Conflict", "", "{\"error\": \"privacy is on\"}\n");
		return;
	}
	file = open(keyframe_path, O_RDONLY | O_NOFOLLOW);
	if (file >= 0) {
		if (fstat(file, &st) == 0 && S_ISREG(st.st_mode) && time(NULL) - st.st_mtime <= KEYFRAME_STALE_S)
			n = read(file, frame, sizeof(frame));
		close(file);
	}
	if (n <= 0 || n == (ssize_t)sizeof(frame)) {
		respond(fd, "503 Service Unavailable", "", "{\"error\": \"no picture at the moment\"}\n");
		return;
	}
	h = snprintf(head, sizeof(head),
		     "HTTP/1.1 200 OK\r\nServer: speakd\r\nContent-Type: video/h264\r\nContent-Length: %ld\r\n"
		     "Cache-Control: no-store\r\nConnection: close\r\n\r\n", (long)n);
	if (send_all(fd, (unsigned char *)head, h) == 0) {
		struct timeval tv = { 10, 0 };

		setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
		send_all(fd, frame, n);
	}
}

static void text_value(const char *text, const char *key, char *out, size_t outsz);

/* One of watchd's values for a JSON answer: a number as it is, a word in
 * quotes, null when there is none. */
static void watch_json(const char *text, const char *key, int number, char *out, size_t outsz)
{
	char v[170];
	size_t i;

	text_value(text, key, v, sizeof(v));
	for (i = 0; number && v[i]; i++)
		if (v[i] < '0' || v[i] > '9')
			v[0] = 0;
	if (!v[0] || (number && strlen(v) > 9))
		snprintf(out, outsz, "null");
	else if (number)
		snprintf(out, outsz, "%s", v);
	else
		snprintf(out, outsz, "\"%s\"", v);
}

/* GET /health: how the camera itself is. */
static void health_report(int fd)
{
	char watch[700] = "", slot[8] = "null", starts[16] = "null";
	char network[24], picture[24], storage[24], written[24] = "null", life[8] = "null", wifi_restarts[16], service_restarts[16], trimmed[16], row[16], wlast[180];
	char data_free[24] = "null", data_size[24] = "null";
	char line[96], temperature[32] = "null", path[64];
	long uptime = number_in("/proc/uptime"), free_kb = 0, v, hottest = -1;
	struct statvfs tmp, data;
	int tmp_used = -1, i;
	FILE *f = fopen("/proc/meminfo", "r");

	if (f) {
		while (fgets(line, sizeof(line), f))
			if (sscanf(line, "MemFree: %ld", &v) == 1 || sscanf(line, "Buffers: %ld", &v) == 1 ||
			    sscanf(line, "Cached: %ld", &v) == 1)
				free_kb += v;
		fclose(f);
	}
	for (i = 0; i < THERMAL_ZONES; i++) {
		snprintf(path, sizeof(path), THERMAL_PATH, i);
		v = number_in(path);
		if (v > hottest)
			hottest = v;
	}
	if (hottest > 0)
		snprintf(temperature, sizeof(temperature), "%ld.%ld", hottest / 1000, hottest % 1000 / 100);
	if (statvfs("/tmp", &tmp) == 0 && tmp.f_blocks)
		tmp_used = (int)(100 - tmp.f_bavail * 100ULL / tmp.f_blocks);
	/* the partition of the settings and the clips: what the kernel has in
	 * memory about it, so this asks nothing of the storage itself */
	if ((statvfs(settings_dir, &data) == 0 || statvfs(clips_dir, &data) == 0) && data.f_blocks) {
		snprintf(data_free, sizeof(data_free), "%llu", (unsigned long long)data.f_bavail * data.f_frsize / 1024);
		snprintf(data_size, sizeof(data_size), "%llu", (unsigned long long)data.f_blocks * data.f_frsize / 1024);
	}
	if (starts_path) {
		v = number_in(starts_path);
		if (v >= 0 && v < 1000000000)
			snprintf(starts, sizeof(starts), "%ld", v);
	}
	if (watch_status) {
		int wfd = open(watch_status, O_RDONLY | O_NOFOLLOW);
		ssize_t n = wfd >= 0 ? read(wfd, watch, sizeof(watch) - 1) : -1;

		if (wfd >= 0)
			close(wfd);
		watch[n > 0 ? n : 0] = 0;
	}
	watch_json(watch, "network", 0, network, sizeof(network));
	watch_json(watch, "picture", 0, picture, sizeof(picture));
	watch_json(watch, "storage", 0, storage, sizeof(storage));
	/* how much the eMMC has been written to since the start: the tenth
	 * number of its line in /proc/diskstats is 512-byte sectors */
	f = fopen("/proc/diskstats", "r");
	while (f && fgets(line, sizeof(line), f)) {
		char name[32];
		unsigned long long sectors;

		if (sscanf(line, "%*u %*u %31s %*u %*u %*u %*u %*u %*u %llu", name, &sectors) == 2 && !strcmp(name, "mmcblk0")) {
			snprintf(written, sizeof(written), "%llu", sectors / 2);
			break;
		}
	}
	if (f)
		fclose(f);
	/* the chip's own estimate of its wear, two numbers of 1 (up to 10 per
	 * cent used) to 11 (past its life); 0 is "the chip does not say" */
	f = fopen("/sys/block/mmcblk0/device/life_time", "r");
	if (f) {
		unsigned int a = 0, b = 0;

		if (fgets(line, sizeof(line), f) && sscanf(line, "%x %x", &a, &b) == 2 && (a || b) && a <= 11 && b <= 11)
			snprintf(life, sizeof(life), "%u", (a > b ? a : b) * 10);
		fclose(f);
	}
	watch_json(watch, "wifi_restarts", 1, wifi_restarts, sizeof(wifi_restarts));
	watch_json(watch, "service_restarts", 1, service_restarts, sizeof(service_restarts));
	watch_json(watch, "logs_trimmed", 1, trimmed, sizeof(trimmed));
	watch_json(watch, "restarts_in_a_row", 1, row, sizeof(row));
	watch_json(watch, "last", 0, wlast, sizeof(wlast));
	/* which image slot is running: watchd reads it from the kernel's command
	 * line, which this user may not */
	{
		char v[8];

		text_value(watch, "slot", v, sizeof(v));
		if ((v[0] == 'a' || v[0] == 'b') && !v[1])
			snprintf(slot, sizeof(slot), "\"%c\"", v[0]);
	}
	respond(fd, "200 OK", "",
		"{\"uptime\": %ld, \"time\": %ld, \"temperature\": %s, \"memory_free\": %ld, \"tmp_used\": %d, "
		"\"clock_settable\": %s, \"slot\": %s, \"stream_starts\": %s, \"network\": %s, \"picture\": %s, \"storage\": %s, "
		"\"storage_written\": %s, \"storage_life_used\": %s, \"storage_free\": %s, \"storage_size\": %s, "
		"\"wifi_restarts\": %s, \"service_restarts\": %s, \"logs_trimmed\": %s, \"restarts_in_a_row\": %s, "
		"\"watchdog_last\": %s}\n",
		uptime, (long)time(NULL), temperature, free_kb, tmp_used, clock_ours ? "true" : "false", slot, starts,
		network, picture, storage, written, life, data_free, data_size, wifi_restarts, service_restarts, trimmed, row,
		wlast);
}

/* The camera has no clock that keeps time across a restart and asks no time
 * server: whoever manages it tells it the time (PUT /time, seconds since
 * 1970). To set the clock and nothing else, this process keeps that one
 * privilege (CAP_SYS_TIME) when it gives up root. */
static void keep_the_clock(void)
{
	struct __user_cap_header_struct h = { _LINUX_CAPABILITY_VERSION_3, 0 };
	struct __user_cap_data_struct d[2];

	memset(d, 0, sizeof(d));
	d[0].permitted = d[0].effective = 1u << CAP_SYS_TIME;
	if (syscall(SYS_capset, &h, d) == 0)
		clock_ours = 1;
	else
		perror("speakd: the clock cannot be set from here");
	prctl(PR_SET_KEEPCAPS, 0);
}

/* The first login that is accepted after a start leaves a mark beside the
 * stream's state file: proof, for slotctl (native/slotctl.c), that the camera
 * can be reached and managed with the image that is running. */
static void mark_reached(void)
{
	static int done;
	char path[230], *slash;
	int fd;

	if (done)
		return;
	snprintf(path, sizeof(path) - 12, "%s", state_path);
	slash = strrchr(path, '/');
	strcpy(slash ? slash + 1 : path, "reached");
	fd = open(path, O_WRONLY | O_CREAT, 0644);
	if (fd >= 0) {
		close(fd);
		done = 1;
	}
}

/* Ask the light to flash: ledd looks at the time of this file. */
static int ask_identify(void)
{
	char path[230], *slash;
	int fd;

	snprintf(path, sizeof(path) - 12, "%s", state_path);
	slash = strrchr(path, '/');
	strcpy(slash ? slash + 1 : path, "identify");
	unlink(path);
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return -1;
	close(fd);
	return 0;
}

/* TweetNaCl asks us for random bytes. */
void randombytes(unsigned char *out, unsigned long long n)
{
	int fd = open("/dev/urandom", O_RDONLY);
	unsigned long long got = 0;

	while (fd >= 0 && got < n) {
		ssize_t r = read(fd, out + got, n - got);

		if (r <= 0)
			break;
		got += r;
	}
	if (fd >= 0)
		close(fd);
	if (got != n) {
		fprintf(stderr, "speakd: no random numbers\n");
		exit(1);
	}
}

static int keyd_flag(const char *name)
{
	char path[260];

	snprintf(path, sizeof(path), "%s/%s", keyd_dir, name);
	return access(path, F_OK) == 0;
}

/* Exactly 2 * n hexadecimal digits at s into out; 0 when they were that. */
static int unhex(const char *s, size_t digits, unsigned char *out, size_t n)
{
	size_t i;

	if (digits != 2 * n)
		return -1;
	for (i = 0; i < n; i++) {
		int hi = s[2 * i], lo = s[2 * i + 1];

		if (!isxdigit(hi) || !isxdigit(lo))
			return -1;
		hi = isdigit(hi) ? hi - '0' : tolower(hi) - 'a' + 10;
		lo = isdigit(lo) ? lo - '0' : tolower(lo) - 'a' + 10;
		out[i] = hi << 4 | lo;
	}
	return 0;
}

/* POST /claim: the body's three lines. Returns the HTTP status to give. */
static const char *take_claim(char *body, const char **why)
{
	unsigned char their_pk[32], nonce[24];
	/* 16 bytes of padding, the 16-byte seal, the longest message, and room to spare */
	static unsigned char c[16 + 16 + CLAIM_USER_MAX + 1 + CLAIM_PASS_MAX + 16], m[sizeof(c)];
	char a1[CLAIM_USER_MAX + CLAIM_PASS_MAX + 40], ha1[33], path[230], tmp[240], *slash;
	char *line[3], *user, *pass;
	size_t len[3], clen, mlen, i, ulen, plen;
	int k, fd, n;

	for (k = 0; k < 3; k++) {
		size_t raw;

		line[k] = body;
		raw = strcspn(body, "\n");
		if (k < 2 && body[raw] != '\n') {
			*why = "three lines of hexadecimal";
			return "400 Bad Request";
		}
		len[k] = raw && body[raw - 1] == '\r' ? raw - 1 : raw;
		body += raw + (k < 2);
	}
	clen = len[2] / 2;
	if (unhex(line[0], len[0], their_pk, 32) < 0 || unhex(line[1], len[1], nonce, 24) < 0 || clen < 16 + 3 ||
	    clen > 16 + CLAIM_USER_MAX + 1 + CLAIM_PASS_MAX || unhex(line[2], len[2], c + 16, clen) < 0) {
		*why = "three lines of hexadecimal";
		return "400 Bad Request";
	}
	memset(c, 0, 16);
	if (crypto_box_open(m, c, 16 + clen, nonce, their_pk, box_sk) != 0) {
		claim_failures++;
		*why = "could not read the login";
		return "400 Bad Request";
	}
	mlen = clen - 16;
	user = (char *)m + 32;
	user[mlen] = 0;
	ulen = strcspn(user, "\n");
	pass = user + ulen + 1;
	plen = ulen < mlen ? mlen - ulen - 1 : 0;
	*why = "a user name of a-z, 0-9, - and _ (1 to 32), a line end, a password of 8 to 128 printable characters";
	if (ulen < 1 || ulen > CLAIM_USER_MAX || ulen >= mlen || plen < CLAIM_PASS_MIN || plen > CLAIM_PASS_MAX)
		goto bad;
	for (i = 0; i < ulen; i++)
		if (!(islower((unsigned char)user[i]) || isdigit((unsigned char)user[i]) || user[i] == '-' || user[i] == '_'))
			goto bad;
	for (i = 0; i < plen; i++)
		if (pass[i] < 0x20 || pass[i] > 0x7e)
			goto bad;
	user[ulen] = 0;
	snprintf(a1, sizeof(a1), "%s:" REALM ":%s", user, pass);
	md5_hex(a1, ha1);
	snprintf(path, sizeof(path) - 16, "%s", state_path);
	slash = strrchr(path, '/');
	strcpy(slash ? slash + 1 : path, "claim-request");
	snprintf(tmp, sizeof(tmp), "%s.new", path);
	n = snprintf(a1, sizeof(a1), "%s:%s\n", user, ha1);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0600);
	k = fd >= 0 && write(fd, a1, n) == n && close(fd) == 0 && rename(tmp, path) == 0;
	memset(m, 0, sizeof(m));
	memset(a1, 0, sizeof(a1));
	if (!k) {
		*why = "could not hand the login on";
		return "500 Internal Server Error";
	}
	*why = NULL;
	return "200 OK";
bad:
	memset(m, 0, sizeof(m));
	claim_failures++;
	return "400 Bad Request";
}

/* GET and POST /claim, the only requests answered without a login. */
static void claim(int fd, const char *method, const char *head_end, long have, long length)
{
	char body[CLAIM_BODY_MAX + 1], key[65];
	const char *status, *why = NULL;
	int unclaimed = keyd_flag("unclaimed"), window = unclaimed && keyd_flag("window"), i;

	if (!strcmp(method, "GET")) {
		for (i = 0; i < 32; i++)
			snprintf(key + 2 * i, 3, "%02x", box_pk[i]);
		respond(fd, "200 OK", "", "{\"unclaimed\": %s, \"window\": %s, \"key\": \"%s\"}\n",
			unclaimed ? "true" : "false", window ? "true" : "false", unclaimed ? key : "");
		return;
	}
	if (strcmp(method, "POST")) {
		respond(fd, "405 Method Not Allowed", "", "{\"error\": \"GET or POST\"}\n");
		return;
	}
	if (length < 1 || length > CLAIM_BODY_MAX) {
		respond(fd, "413 Payload Too Large", "", "{\"error\": \"at most %d bytes\"}\n", CLAIM_BODY_MAX);
		return;
	}
	if (have > length)
		have = length;
	memcpy(body, head_end, have);
	if (have + read_body(fd, (unsigned char *)body + have, length - have, 10) != length) {
		respond(fd, "400 Bad Request", "", "{\"error\": \"the body stopped short\"}\n");
		return;
	}
	body[length] = 0;
	if (!unclaimed)
		respond(fd, "409 Conflict", "", "{\"error\": \"the camera already has a login\"}\n");
	else if (!window)
		respond(fd, "403 Forbidden", "", "{\"error\": \"press the button on the camera first\"}\n");
	else if (claim_failures >= CLAIM_FAILURES_MAX)
		respond(fd, "429 Too Many Requests", "", "{\"error\": \"too many failed attempts\"}\n");
	else {
		status = take_claim(body, &why);
		if (why)
			respond(fd, status, "", "{\"error\": \"%s\"}\n", why);
		else
			respond(fd, status, "", "{\"claimed\": true}\n");
	}
	memset(body, 0, sizeof(body));
}

/* One value of the updater's status file ("key=value" lines) into out,
 * with nothing in it that could break a JSON string. 0 when the file is
 * there. */
static char update_text[1024];	/* the status file as it was read last */

/* Reads the updater's status file, all of it at once; 0 when it is there. */
static int update_read(void)
{
	int fd = update_status ? open(update_status, O_RDONLY | O_NOFOLLOW) : -1;
	ssize_t n;

	update_text[0] = 0;
	if (fd < 0)
		return -1;
	n = read(fd, update_text, sizeof(update_text) - 1);
	close(fd);
	if (n < 0)
		return -1;
	update_text[n] = 0;
	return 0;
}

static void text_value(const char *text, const char *key, char *out, size_t outsz);

static void update_value(const char *key, char *out, size_t outsz)
{
	text_value(update_text, key, out, outsz);
}

/* One value of "key=value" lines, with nothing in it that could break a
 * JSON string. */
static void text_value(const char *text, const char *key, char *out, size_t outsz)
{
	size_t klen = strlen(key), i, n;
	const char *p = text;

	out[0] = 0;
	while (*p) {
		const char *eol = strchr(p, '\n');

		n = eol ? (size_t)(eol - p) : strlen(p);
		if (n > klen && !strncmp(p, key, klen) && p[klen] == '=') {
			n -= klen + 1;
			if (n >= outsz)
				n = outsz - 1;
			memcpy(out, p + klen + 1, n);
			out[n] = 0;
		}
		if (!eol)
			break;
		p = eol + 1;
	}
	for (i = 0; out[i]; i++)
		if (out[i] < 32 || out[i] > 126 || out[i] == '"' || out[i] == '\\')
			out[i] = '?';
}

static void update_report(int fd)
{
	char state[24], detail[200], name[24], seq[12], last_name[24], last_slot[4], last_result[16];

	if (update_read() < 0) {
		respond(fd, "503 Service Unavailable", "", "{\"error\": \"the updater is not running\"}\n");
		return;
	}
	update_value("state", state, sizeof(state));
	update_value("detail", detail, sizeof(detail));
	update_value("name", name, sizeof(name));
	update_value("seq", seq, sizeof(seq));
	update_value("last_name", last_name, sizeof(last_name));
	update_value("last_slot", last_slot, sizeof(last_slot));
	update_value("last_result", last_result, sizeof(last_result));
	respond(fd, "200 OK", "",
		"{\"state\": \"%s\", \"detail\": \"%s\", \"name\": \"%s\", \"seq\": %d, \"last_name\": \"%s\", "
		"\"last_slot\": \"%s\", \"last_result\": \"%s\"}\n",
		state, detail, name, atoi(seq), last_name, last_slot, last_result);
}

/* POST /update: the body goes straight into a file beside the place where
 * the updater looks, and is moved there when all of it has come. first/have:
 * what arrived with the headers. Nothing of it is looked at here. */
static void take_update(int fd, const unsigned char *first, long have, long length)
{
	static unsigned char chunk[16384];
	char part[260], state[24] = "";
	long got = 0;
	long long deadline = now_ms() + UPDATE_SECONDS * 1000L;
	const char *refuse = NULL, *text = "";
	int out = -1;

	if (update_file && strlen(update_file) <= sizeof(part) - 8 && update_read() == 0)
		update_value("state", state, sizeof(state));
	if (!state[0]) {
		refuse = "503 Service Unavailable";
		text = "the updater is not running";
	} else if (!strcmp(state, "checking") || !strcmp(state, "writing") || !strcmp(state, "restarting")) {
		refuse = "409 Conflict";
		text = "an update is being installed";
	} else if (length < UPDATE_MIN) {
		refuse = "400 Bad Request";
		text = "send an update file";
	} else {
		snprintf(part, sizeof(part), "%s.part", update_file);
		unlink(part);
		out = open(part, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
		if (out < 0) {
			refuse = "500 Internal Server Error";
			text = "no place to put it";
		}
	}
	if (refuse) {
		/* take what the client is sending, so that it reads our answer */
		read_body(fd, NULL, length - have, 30);
		respond(fd, refuse, "", "{\"error\": \"%s\"}\n", text);
		return;
	}
	fchmod(out, 0600);
	while (got < length) {
		const unsigned char *p = chunk;
		long n;

		if (got < have) {
			p = first + got;
			n = have - got;
		} else {
			ssize_t r;

			if (now_ms() > deadline)
				break;
			n = length - got > (long)sizeof(chunk) ? (long)sizeof(chunk) : length - got;
			r = recv(fd, chunk, n, 0);
			if (r < 0 && errno == EINTR)
				continue;
			if (r <= 0)
				break;
			n = r;
		}
		got += n;
		while (n > 0) {
			ssize_t w = write(out, p, n);

			if (w < 0 && errno == EINTR)
				continue;
			if (w <= 0)
				break;
			p += w;
			n -= w;
		}
		if (n > 0) {
			read_body(fd, NULL, length - got, 30);
			got = -1;
			break;
		}
	}
	if (close(out) < 0 || got != length) {
		unlink(part);
		if (got < 0)
			respond(fd, "507 Insufficient Storage", "", "{\"error\": \"it could not be stored\"}\n");
		else
			respond(fd, "400 Bad Request", "", "{\"error\": \"the body stopped short\"}\n");
		return;
	}
	if (rename(part, update_file) < 0) {
		unlink(part);
		respond(fd, "500 Internal Server Error", "", "{\"error\": \"it could not be handed over\"}\n");
		return;
	}
	fprintf(stderr, "speakd: an update of %ld bytes was handed to the updater\n", length);
	respond(fd, "202 Accepted", "", "{\"update\": \"received\", \"bytes\": %ld}\n", length);
}

/* GET /wifi: what wifid's status file says, and our key for POST /wifi. */
static void wifi_report(int fd)
{
	static char text[1024], names[WIFI_NETWORKS_MAX * 70 + 8];
	char state[24], address[24], v[72], result[90], country[4], current[8] = "null", signal[16] = "null", key[65];
	int file = wifi_status ? open(wifi_status, O_RDONLY | O_NOFOLLOW) : -1, i, count;
	ssize_t n = file >= 0 ? read(file, text, sizeof(text) - 1) : -1;
	size_t at = 0;

	if (file >= 0)
		close(file);
	if (n < 0) {
		respond(fd, "503 Service Unavailable", "", "{\"error\": \"Wi-Fi is not looked after in this image\"}\n");
		return;
	}
	text[n] = 0;
	text_value(text, "state", state, sizeof(state));
	text_value(text, "address", address, sizeof(address));
	text_value(text, "result", result, sizeof(result));
	text_value(text, "country", country, sizeof(country));
	text_value(text, "current", v, sizeof(v));
	if (isdigit((unsigned char)v[0]) && !v[1])
		strcpy(current, v);
	text_value(text, "signal", v, sizeof(v));
	if (v[0] == '-' && strlen(v) < 6 && atoi(v) < 0)
		snprintf(signal, sizeof(signal), "%d", atoi(v));
	text_value(text, "count", v, sizeof(v));
	count = atoi(v);
	names[0] = 0;
	for (i = 0; i < count && i < WIFI_NETWORKS_MAX; i++) {
		char name[16];
		size_t k;

		snprintf(name, sizeof(name), "ssid%d", i);
		text_value(text, name, v, sizeof(v));
		for (k = 0; v[k]; k++)
			if (!isxdigit((unsigned char)v[k]))
				v[0] = 0;
		at += snprintf(names + at, sizeof(names) - at, "%s\"%s\"", i ? ", " : "", v);
	}
	text_value(text, "seq", v, sizeof(v));
	for (i = 0; i < 32; i++)
		snprintf(key + 2 * i, 3, "%02x", box_pk[i]);
	respond(fd, "200 OK", "",
		"{\"state\": \"%s\", \"current\": %s, \"address\": \"%s\", \"signal\": %s, \"networks\": [%s], "
		"\"max\": %d, \"country\": \"%s\", \"seq\": %d, \"result\": \"%s\", \"key\": \"%s\"}\n",
		state, current, address, signal, names, WIFI_NETWORKS_MAX, country, atoi(v), result, key);
}

/* POST /wifi: opens the sealed request and hands it to wifid as one line.
 * Returns the status line; *why is the error text, or NULL. */
static const char *take_wifi(char *body, int seq_now, const char **why)
{
	unsigned char their_pk[32], nonce[24];
	static unsigned char c[16 + 16 + WIFI_PLAIN_MAX + 16], m[sizeof(c)];
	char tmp[260], *line[3], *text;
	size_t len[3], clen, mlen, i;
	int k, fd, ok;

	for (k = 0; k < 3; k++) {
		size_t raw;

		line[k] = body;
		raw = strcspn(body, "\n");
		if (k < 2 && body[raw] != '\n') {
			*why = "three lines of hexadecimal";
			return "400 Bad Request";
		}
		len[k] = raw && body[raw - 1] == '\r' ? raw - 1 : raw;
		body += raw + (k < 2);
	}
	clen = len[2] / 2;
	if (unhex(line[0], len[0], their_pk, 32) < 0 || unhex(line[1], len[1], nonce, 24) < 0 || clen < 16 + 8 ||
	    clen > 16 + WIFI_PLAIN_MAX || unhex(line[2], len[2], c + 16, clen) < 0) {
		*why = "three lines of hexadecimal";
		return "400 Bad Request";
	}
	memset(c, 0, 16);
	if (crypto_box_open(m, c, 16 + clen, nonce, their_pk, box_sk) != 0) {
		*why = "could not read the request (ask GET /wifi for the key again)";
		return "400 Bad Request";
	}
	mlen = clen - 16;
	text = (char *)m + 32;
	/* letters and digits in lines: one line for wifid, which checks the rest */
	for (i = 0; i < mlen; i++) {
		if (text[i] == '\n')
			text[i] = ' ';
		else if (!isalnum((unsigned char)text[i])) {
			memset(m, 0, sizeof(m));
			*why = "add or remove, the number from GET /wifi, a name in hexadecimal, a key in hexadecimal";
			return "400 Bad Request";
		}
	}
	text[mlen] = '\n';
	/* the second word is the list's number as the sender saw it: it must be
	 * the present one, and it is not handed on */
	{
		char *first = memchr(text, ' ', mlen), *second = first ? memchr(first + 1, ' ', mlen - (first + 1 - text)) : NULL;
		char number[12];
		size_t digits = second ? (size_t)(second - first - 1) : 0, k;

		if (!second || digits < 1 || digits > 9) {
			memset(m, 0, sizeof(m));
			*why = "add or remove, the number from GET /wifi, a name in hexadecimal, a key in hexadecimal";
			return "400 Bad Request";
		}
		for (k = 0; k < digits; k++)
			if (!isdigit((unsigned char)first[1 + k]))
				digits = 0;
		memcpy(number, first + 1, digits);
		number[digits] = 0;
		if (!digits || atoi(number) != seq_now) {
			memset(m, 0, sizeof(m));
			*why = "the list of networks has changed since: ask GET /wifi again";
			return "409 Conflict";
		}
		memmove(first, second, mlen + 1 - (second - text));
		mlen -= second - first;
	}
	snprintf(tmp, sizeof(tmp), "%s.new", wifi_request);
	unlink(tmp);
	fd = open(tmp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
	ok = fd >= 0 && write(fd, text, mlen + 1) == (ssize_t)(mlen + 1);
	if (fd >= 0 && close(fd) < 0)
		ok = 0;
	ok = ok && rename(tmp, wifi_request) == 0;
	memset(m, 0, sizeof(m));
	if (!ok) {
		unlink(tmp);
		*why = "could not hand the request on";
		return "500 Internal Server Error";
	}
	*why = NULL;
	return "202 Accepted";
}

static int playing(void)
{
	int status;

	if (player && waitpid(player, &status, WNOHANG) != 0)
		player = 0;
	return player != 0;
}

/* A child of ours feeds the sound to "speak" and waits for it; we go back to
 * answering requests. The child is its own process group, so /stop can end
 * it and the player together. */
static int start_playing(unsigned char *wav, long n, int volume)
{
	pid_t pid = fork();

	if (pid < 0)
		return -1;
	if (pid == 0) {
		int p[2];
		pid_t sp;
		long off = 0;

		setpgid(0, 0);
		signal(SIGPIPE, SIG_IGN);
		if (pipe(p) < 0)
			_exit(1);
		sp = fork();
		if (sp == 0) {
			char vol[16];

			dup2(p[0], 0);
			close(p[0]);
			close(p[1]);
			snprintf(vol, sizeof(vol), "%d", volume);
			if (volume >= 0)
				execl(speak_path, "speak", "--volume", vol, "-", (char *)NULL);
			else
				execl(speak_path, "speak", "-", (char *)NULL);
			_exit(127);
		}
		close(p[0]);
		while (sp > 0 && off < n) {
			ssize_t w = write(p[1], wav + off, n - off);

			if (w < 0 && errno == EINTR)
				continue;
			if (w <= 0)
				break;
			off += w;
		}
		close(p[1]);
		if (sp > 0)
			waitpid(sp, NULL, 0);
		_exit(0);
	}
	setpgid(pid, pid);
	player = pid;
	return 0;
}

static void serve(int fd)
{
	char head[HEADMAX + 1], method[8], path[128], val[700], nonce[72], extra[200], uri[300];
	struct timeval tv = { 5, 0 };
	int n = 0, one = 1, volume = -1, big;
	long length = 0;
	long long head_deadline = now_ms() + HEAD_SECONDS * 1000L;
	char *end = NULL, *q;

	setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
	tv.tv_sec = 1;
	setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
	setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	while (n < HEADMAX) {
		ssize_t r = recv(fd, head + n, HEADMAX - n, 0);

		/* a client that sends its headers a byte at a time does not keep
		 * everybody else waiting for hours */
		if (r <= 0 || now_ms() > head_deadline)
			return;
		n += r;
		head[n] = 0;
		/* the first bytes of a body may already be here, and a body may hold
		 * anything; strstr stops at a zero byte, so one inside the headers
		 * simply means they are never found complete */
		end = strstr(head, "\r\n\r\n");
		if (end)
			break;
	}
	if (!end || sscanf(head, "%7s %127s HTTP/1.%*d", method, path) != 2) {
		respond(fd, "400 Bad Request", "", "{\"error\": \"bad request\"}\n");
		return;
	}
	end[2] = 0;		/* the headers, each ending in CR LF */
	if (header(head, "Content-Length", val, sizeof(val)))
		length = strtol(val, NULL, 10);
	big = !strcmp(path, "/update") && !strcmp(method, "POST");
	if (length < 0 || length > (big ? UPDATE_MAX : BODYMAX)) {
		respond(fd, "413 Payload Too Large", "", "{\"error\": \"at most %ld bytes\"}\n",
			big ? UPDATE_MAX : (long)BODYMAX);
		return;
	}
	if (!strncmp(path, "/claim", 6) && (path[6] == 0 || path[6] == '?')) {
		claim(fd, method, end + 4, n - (end + 4 - head), length);
		return;
	}
	/* what came with the headers already belongs to the body */
	{
		long have = n - (end + 4 - head);
		unsigned char *body = NULL;
		long got = 0;
		int ok;

		if (have > length)
			have = length;
		int waits = header(head, "Expect", extra, sizeof(extra)) && !strncasecmp(extra, "100-continue", 12);

		ok = header(head, "Authorization", val, sizeof(val)) && auth_param(val, "nonce", nonce, sizeof(nonce)) &&
		     nonce_fresh(nonce) && digest_ok(val, method, nonce);
		/* the login must have been made for this very address: one caught
		 * on the network for another request is of no use here */
		if (ok) {
			const char *u = uri;

			ok = auth_param(val, "uri", uri, sizeof(uri)) != 0;
			if (ok && !strncmp(u, "http://", 7))
				u = strchr(u + 7, '/');
			ok = ok && u && !strcmp(u, path);
		}
		if (waits && ok)
			send_all(fd, (const unsigned char *)"HTTP/1.1 100 Continue\r\n\r\n", 25);
		if (!ok) {
			/* take what the client is sending, so that it reads our answer and
			 * tries again; not for long, and not at all from a client that
			 * said it would wait for our word before sending */
			if (!waits) {
				tv.tv_sec = 1;
				setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
				read_body(fd, NULL, length - have, DRAIN_SECONDS);
			}
			make_nonce(nonce);
			snprintf(extra, sizeof(extra),
				 "WWW-Authenticate: Digest realm=\"" REALM "\", nonce=\"%s\", qop=\"auth\"\r\n", nonce);
			respond(fd, "401 Unauthorized", extra, "{\"error\": \"log in\"}\n");
			return;
		}
		mark_reached();
		if (!strcmp(path, "/update") && !strcmp(method, "POST")) {
			/* a new image is only kept when the camera is seen to work with
			 * it, picture included (native/slotctl.c): with the picture
			 * switched off it would be sent back */
			if (setting_value("privacy")) {
				tv.tv_sec = 1;
				setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
				read_body(fd, NULL, length - have, DRAIN_SECONDS);
				respond(fd, "409 Conflict", "", "{\"error\": \"switch privacy off first\"}\n");
				return;
			}
			take_update(fd, (unsigned char *)end + 4, have, length);
			return;
		}
		if (length) {
			body = malloc(length + 1);
			if (!body) {
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"no memory\"}\n");
				return;
			}
			memcpy(body, end + 4, have);
			got = have + read_body(fd, body + have, length - have, 30);
			body[got] = 0;
			if (got != length) {
				free(body);
				respond(fd, "400 Bad Request", "", "{\"error\": \"the body stopped short\"}\n");
				return;
			}
		}
		q = strchr(path, '?');
		if (q) {
			*q++ = 0;
			if (!strncmp(q, "volume=", 7)) {
				volume = atoi(q + 7);
				if (volume < 0 || volume > 100)
					volume = -1;
			}
		}
		if (!strcmp(path, "/status") && !strcmp(method, "GET")) {
			int count, level, moving = motion_now(&count, &level), state, light;
			int picture = picture_now(&state, &light);
			char lux[16] = "null", zones[ZONES_TEXT_MAX + 1];

			/* with privacy on there is nothing to say about the picture, at
			 * once and not only when the pipeline's files have grown old */
			if (setting_value("privacy")) {
				picture = -1;
				moving = -1;
			}
			read_zones(zones, sizeof(zones));
			if (picture == 0 && light >= 0)
				snprintf(lux, sizeof(lux), "%d", light);
			respond(fd, "200 OK", "",
				"{\"playing\": %s, \"speaker_volume\": %d, \"mic_volume\": %d, \"night_vision\": \"%s\", "
				"\"viewers\": %d, \"status_light\": %s, \"ir_fixed\": %s, \"ir_level\": %d, "
				"\"motion\": %s, \"motion_sensitivity\": %d, \"motion_level\": %d, "
				"\"motion_zones\": \"%s\", \"motion_zones_max\": %d, "
				"\"night\": %s, \"light_level\": %s, "
				"\"flip\": %s, \"mirror\": %s, \"bitrate\": %d, \"key_frame_distance\": %d, \"frame_rate\": %d, "
				"\"privacy\": %s, \"light\": %s, \"light_colour\": \"%06x\", "
				"\"record\": %s, \"record_space\": %d, "
				"\"ssh\": %s, \"ssh_button\": %s, \"button_pressed\": %s, \"watchdog\": %s, "
				"\"sound_baby_cry\": %s, \"sound_dog_bark\": %s, \"sound_glass_break\": %s, "
				"\"sound_smoke_alarm\": %s, \"sound_anomaly\": %s, "
				"\"second_stream\": %s, \"second_size\": \"%s\", \"second_frame_rate\": %d, "
				"\"second_bitrate\": %d, \"sound_advance\": %d}\n",
				playing() ? "true" : "false", read_volume(), read_setting("mic-volume", 10, 12),
				night_names[read_setting("night-vision", 0, 2)], viewers(),
				read_setting("status-light", 1, 1) ? "true" : "false",
				read_setting("ir-fixed", 0, 1) ? "true" : "false", read_setting("ir-level", IR_LEVEL_DEFAULT, 100),
				moving < 0 ? "null" : moving ? "true" : "false",
				read_setting("motion-sensitivity", MOTION_SENSITIVITY_DEFAULT, 100), level, zones, ZONES_MAX,
				picture < 0 ? "null" : state >= NIGHT_FIRST && state <= NIGHT_LAST ? "true" : "false", lux,
				setting_value("flip") ? "true" : "false", setting_value("mirror") ? "true" : "false",
				setting_value("bitrate"), setting_value("key-frame-distance"), setting_value("frame-rate"),
				setting_value("privacy") ? "true" : "false", setting_value("light") ? "true" : "false",
				(unsigned)read_setting("light-colour", LIGHT_COLOUR_DEFAULT, LIGHT_COLOUR_MAX),
				setting_value("record") ? "true" : "false", setting_value("record-space"),
				setting_value("ssh") ? "true" : "false", keyd_flag("ssh") ? "true" : "false",
				keyd_flag("pressed") ? "true" : "false", setting_value("watchdog") ? "true" : "false",
				setting_value("sound-baby-cry") ? "true" : "false",
				setting_value("sound-dog-bark") ? "true" : "false",
				setting_value("sound-glass-break") ? "true" : "false",
				setting_value("sound-smoke-alarm") ? "true" : "false",
				setting_value("sound-anomaly") ? "true" : "false",
				setting_value("second-stream") ? "true" : "false", second_size(),
				setting_value("second-frame-rate"), setting_value("second-bitrate"),
				setting_value("sound-advance"));
		} else if (!strcmp(path, "/motion-zones") && !strcmp(method, "GET")) {
			char zones[ZONES_TEXT_MAX + 1];

			read_zones(zones, sizeof(zones));
			respond(fd, "200 OK", "", "%s\n", zones);
		} else if (!strcmp(path, "/motion-zones") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			char zones[ZONES_TEXT_MAX + 1];

			if (got > ZONES_TEXT_MAX || zones_text(body ? (char *)body : "", zones, sizeof(zones)) < 0)
				respond(fd, "400 Bad Request", "",
					"{\"error\": \"up to %d zones as left,top,width,height in per cent, separated by ;\"}\n",
					ZONES_MAX);
			else if (write_zones(zones) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%s\n", zones);
		} else if (!strcmp(path, "/clips") && !strcmp(method, "GET")) {
			clips_list(fd);
		} else if (!strncmp(path, "/clips/", 7) && (!strcmp(method, "GET") || !strcmp(method, "DELETE"))) {
			const char *stem = path + 7;

			if (!clip_stem(stem, strlen(stem))) {
				respond(fd, "404 Not Found", "", "{\"error\": \"no such clip\"}\n");
			} else if (!strcmp(method, "GET")) {
				clip_send(fd, stem);
			} else {
				char file[300];

				snprintf(file, sizeof(file), "%s/%s.h264", clips_dir, stem);
				if (unlink(file) < 0)
					respond(fd, "404 Not Found", "", "{\"error\": \"no such clip\"}\n");
				else
					respond(fd, "200 OK", "", "{\"deleted\": true}\n");
			}
		} else if (!strcmp(path, "/snapshot") && !strcmp(method, "GET")) {
			snapshot(fd);
		} else if (!strcmp(path, "/health") && !strcmp(method, "GET")) {
			health_report(fd);
		} else if (!strcmp(path, "/time") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			long v = body && isdigit(body[0]) && strlen((char *)body) < 12 ? atol((char *)body) : -1;
			struct timespec t = { v, 0 };

			if (v < TIME_MIN || v > TIME_MAX)
				respond(fd, "400 Bad Request", "", "{\"error\": \"seconds since 1970, of a year from 2026 to 2037\"}\n");
			else if (!clock_ours || clock_settime(CLOCK_REALTIME, &t) < 0)
				respond(fd, "503 Service Unavailable", "", "{\"error\": \"the clock cannot be set\"}\n");
			else
				respond(fd, "200 OK", "", "{\"time\": %ld}\n", (long)time(NULL));
		} else if (!strcmp(path, "/light-colour") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%06x\n", (unsigned)read_setting("light-colour", LIGHT_COLOUR_DEFAULT, LIGHT_COLOUR_MAX));
		} else if (!strcmp(path, "/light-colour") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			unsigned char rgb[3];
			char hex[7];

			/* six hexadecimal digits: red, green, blue */
			if (!body || sscanf((char *)body, "%6[0-9a-fA-F]", hex) != 1 || strlen(hex) != 6 || !word_is(body, hex) ||
			    unhex(hex, 6, rgb, 3) < 0)
				respond(fd, "400 Bad Request", "", "{\"error\": \"six hexadecimal digits: red, green, blue\"}\n");
			else if (write_setting("light-colour", rgb[0] << 16 | rgb[1] << 8 | rgb[2]) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%02x%02x%02x\n", rgb[0], rgb[1], rgb[2]);
		} else if (!strcmp(path, "/motion") && !strcmp(method, "GET")) {
			int count, level, moving = motion_now(&count, &level);
			char sounds[500];

			sounds_now(sounds, sizeof(sounds));
			respond(fd, "200 OK", "",
				"{\"motion\": %s, \"count\": %d, \"level\": %d, \"sensitivity\": %d, \"sounds\": %s}\n",
				moving < 0 ? "null" : moving ? "true" : "false", count, level,
				read_setting("motion-sensitivity", MOTION_SENSITIVITY_DEFAULT, 100), sounds);
		} else if (!strcmp(path, "/motion-sensitivity") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%d\n", read_setting("motion-sensitivity", MOTION_SENSITIVITY_DEFAULT, 100));
		} else if (!strcmp(path, "/motion-sensitivity") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = body ? atoi((char *)body) : -1;

			if (!body || !isdigit(body[0]) || v < 0 || v > 100)
				respond(fd, "400 Bad Request", "", "{\"error\": \"a number from 0 to 100\"}\n");
			else if (write_setting("motion-sensitivity", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%d\n", v);
		} else if (!strcmp(path, "/ir-fixed") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%s\n", read_setting("ir-fixed", 0, 1) ? "on" : "off");
		} else if (!strcmp(path, "/ir-fixed") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = word_is(body, "on") ? 1 : word_is(body, "off") ? 0 : -1;

			if (v < 0)
				respond(fd, "400 Bad Request", "", "{\"error\": \"on or off\"}\n");
			else if (write_setting("ir-fixed", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%s\n", v ? "on" : "off");
		} else if (!strcmp(path, "/ir-level") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%d\n", read_setting("ir-level", IR_LEVEL_DEFAULT, 100));
		} else if (!strcmp(path, "/ir-level") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = body ? atoi((char *)body) : -1;

			if (!body || !isdigit(body[0]) || v < 0 || v > 100)
				respond(fd, "400 Bad Request", "", "{\"error\": \"a number from 0 to 100\"}\n");
			else if (write_setting("ir-level", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%d\n", v);
		} else if (!strcmp(path, "/status-light") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%s\n", read_setting("status-light", 1, 1) ? "on" : "off");
		} else if (!strcmp(path, "/status-light") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = word_is(body, "on") ? 1 : word_is(body, "off") ? 0 : -1;

			if (v < 0)
				respond(fd, "400 Bad Request", "", "{\"error\": \"on or off\"}\n");
			else if (write_setting("status-light", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%s\n", v ? "on" : "off");
		} else if (!strcmp(path, "/update") && !strcmp(method, "GET")) {
			update_report(fd);
		} else if (!strcmp(path, "/wifi") && !strcmp(method, "GET")) {
			wifi_report(fd);
		} else if (!strcmp(path, "/wifi") && !strcmp(method, "POST")) {
			const char *status, *why = NULL;

			if (!wifi_request || strlen(wifi_request) > 250 || access(wifi_status, R_OK) < 0) {
				respond(fd, "503 Service Unavailable", "", "{\"error\": \"Wi-Fi is not looked after in this image\"}\n");
			} else if (!body || got > WIFI_BODY_MAX) {
				respond(fd, "400 Bad Request", "", "{\"error\": \"three lines of hexadecimal\"}\n");
			} else if (access(wifi_request, F_OK) == 0) {
				respond(fd, "409 Conflict", "", "{\"error\": \"an earlier request is still waiting\"}\n");
			} else {
				static char text[1024], v[16];
				int file = open(wifi_status, O_RDONLY | O_NOFOLLOW);
				ssize_t n = file >= 0 ? read(file, text, sizeof(text) - 1) : -1;

				if (file >= 0)
					close(file);
				text[n > 0 ? n : 0] = 0;
				text_value(text, "seq", v, sizeof(v));
				status = take_wifi((char *)body, atoi(v), &why);
				if (why)
					respond(fd, status, "", "{\"error\": \"%s\"}\n", why);
				else
					respond(fd, status, "", "{\"wifi\": \"received\"}\n");
			}
			if (body)
				memset(body, 0, got);
		} else if (!strcmp(path, "/identify") && !strcmp(method, "POST")) {
			if (ask_identify() < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not ask the light\"}\n");
			else
				respond(fd, "200 OK", "", "{\"identify\": true}\n");
		} else if (!strcmp(path, "/info") && !strcmp(method, "GET")) {
			char id[16], name[48], fw[32], version[32];

			info_value("id", id, sizeof(id));
			info_value("name", name, sizeof(name));
			info_value("firmware", fw, sizeof(fw));
			/* the release's number, for people ("1.0"); "firmware" is the image's own
			 * name ("bench100"), which is what an update file names. Empty before 1.0. */
			info_value("version", version, sizeof(version));
			respond(fd, "200 OK", "",
				"{\"id\": \"%s\", \"name\": \"%s\", \"model\": \"PB04JL\", \"firmware\": \"%s\", "
				"\"version\": \"%s\", "
				"\"rtsp_port\": %d, \"rtsp_second_path\": \"" SECOND_PATH "\", \"api\": %d}\n",
				id, name, fw, version, rtsp_port, CONTROL_API);
		} else if (!strcmp(path, "/speaker-volume") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%d\n", read_volume());
		} else if (!strcmp(path, "/speaker-volume") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = body ? atoi((char *)body) : -1;

			if (!body || !isdigit(body[0]) || v < 0 || v > 100)
				respond(fd, "400 Bad Request", "", "{\"error\": \"a number from 0 to 100\"}\n");
			else if (write_volume(v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%d\n", v);
		} else if (!strcmp(path, "/mic-volume") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%d\n", read_setting("mic-volume", 10, 12));
		} else if (!strcmp(path, "/mic-volume") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = body ? atoi((char *)body) : -1;

			if (!body || !isdigit(body[0]) || v < 0 || v > 12) {
				respond(fd, "400 Bad Request", "", "{\"error\": \"a number from 0 to 12\"}\n");
			} else if (write_setting("mic-volume", v) < 0) {
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			} else {
				apply_mic_volume(v);
				respond(fd, "200 OK", "", "%d\n", v);
			}
		} else if (!strcmp(path, "/second-size") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%s\n", second_size());
		} else if (!strcmp(path, "/second-size") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = word_is(body, SECOND_SMALL_NAME) ? SECOND_SMALL : word_is(body, SECOND_LARGE_NAME) ? SECOND_LARGE : -1;

			if (v < 0)
				respond(fd, "400 Bad Request", "", "{\"error\": \"" SECOND_SMALL_NAME " or " SECOND_LARGE_NAME "\"}\n");
			else if (write_setting("second-size", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%s\n", second_size());
		} else if (!strcmp(path, "/night-vision") && !strcmp(method, "GET")) {
			respond(fd, "200 OK", "", "%s\n", night_names[read_setting("night-vision", 0, 2)]);
		} else if (!strcmp(path, "/night-vision") && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
			int v = word_is(body, "auto") ? 0 : word_is(body, "day") ? 1 : word_is(body, "night") ? 2 : -1;

			if (v < 0)
				respond(fd, "400 Bad Request", "", "{\"error\": \"auto, day or night\"}\n");
			else if (write_setting("night-vision", v) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
			else
				respond(fd, "200 OK", "", "%s\n", night_names[v]);
		} else if (!strcmp(path, "/stop") && !strcmp(method, "POST")) {
			if (playing())
				kill(-player, SIGTERM);
			respond(fd, "200 OK", "", "{\"playing\": false}\n");
		} else if (!strcmp(path, "/play") && !strcmp(method, "POST")) {
			if (got < 44 || memcmp(body, "RIFF", 4) || memcmp(body + 8, "WAVE", 4))
				respond(fd, "415 Unsupported Media Type", "", "{\"error\": \"send a WAV file\"}\n");
			else if (playing())
				respond(fd, "409 Conflict", "", "{\"error\": \"already playing\"}\n");
			else if (start_playing(body, got, volume) < 0)
				respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not start\"}\n");
			else
				respond(fd, "200 OK", "", "{\"playing\": true, \"bytes\": %ld}\n", got);
		} else {
			const struct setting *t = NULL;
			size_t i;

			for (i = 0; i < SETTINGS; i++)
				if (!strcmp(path, settings[i].path))
					t = &settings[i];
			if (t && !strcmp(method, "GET")) {
				if (t->is_switch)
					respond(fd, "200 OK", "", "%s\n", setting_value(t->file) ? "on" : "off");
				else
					respond(fd, "200 OK", "", "%d\n", setting_value(t->file));
			} else if (t && (!strcmp(method, "PUT") || !strcmp(method, "POST"))) {
				int v = t->is_switch ? (word_is(body, "on") ? 1 : word_is(body, "off") ? 0 : -1) : number_is(body);

				if (v < t->min || v > t->max) {
					if (t->is_switch)
						respond(fd, "400 Bad Request", "", "{\"error\": \"on or off\"}\n");
					else
						respond(fd, "400 Bad Request", "", "{\"error\": \"a number from %d to %d\"}\n", t->min,
							t->max);
				} else if (write_setting(t->file, v) < 0) {
					respond(fd, "500 Internal Server Error", "", "{\"error\": \"could not store it\"}\n");
				} else if (t->is_switch) {
					respond(fd, "200 OK", "", "%s\n", v ? "on" : "off");
				} else {
					respond(fd, "200 OK", "", "%d\n", v);
				}
			} else {
				respond(fd, "404 Not Found", "", "{\"error\": \"no such thing here\"}\n");
			}
		}
		free(body);
	}
}

int main(int argc, char **argv)
{
	static const gid_t groups[] = { 3003, 1005 };	/* inet, audio */
	struct sockaddr_in a;
	int lfd, one = 1, port = argc > 1 ? atoi(argv[1]) : 8555;

	cred_path = argc > 2 ? argv[2] : "/data/bench/rtsp.conf";
	if (argc > 4)
		speak_path = argv[4];
	if (argc > 5)
		settings_dir = argv[5];
	if (argc > 6)
		info_path = argv[6];
	if (argc > 7 && atoi(argv[7]) > 0 && atoi(argv[7]) < 65536)
		rtsp_port = atoi(argv[7]);
	if (argc > 8 && strlen(argv[8]) < 200)
		state_path = argv[8];
	if (argc > 9 && strlen(argv[9]) < 200)
		keyd_dir = argv[9];
	if (argc > 11) {
		update_file = argv[10];
		update_status = argv[11];
	}
	if (argc > 13) {
		wifi_request = argv[12];
		wifi_status = argv[13];
	}
	if (argc > 14 && strlen(argv[14]) < 200)
		motion_path = argv[14];
	if (argc > 15 && strlen(argv[15]) < 200)
		picture_path = argv[15];
	if (argc > 16 && strlen(argv[16]) < 200)
		keyframe_path = argv[16];
	if (argc > 17 && strlen(argv[17]) < 200)
		clips_dir = argv[17];
	if (argc > 18)
		watch_status = argv[18];
	if (argc > 19)
		starts_path = argv[19];
	if (argc > 20)
		sound_path = argv[20];
	crypto_box_keypair(box_pk, box_sk);
	md5_self_test("speakd");
	signal(SIGPIPE, SIG_IGN);
	random_hex(secret, 16);
	load_credentials();
	lfd = socket(AF_INET, SOCK_STREAM, 0);
	setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(port);
	if (bind(lfd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(lfd, 4) < 0) {
		perror("speakd: listen");
		return 1;
	}
	if (argc > 3 && atoi(argv[3]) > 0 && getuid() == 0) {
		prctl(PR_SET_KEEPCAPS, 1);	/* see keep_the_clock() */
		give_up_root("speakd", atoi(argv[3]), groups, 2);
		keep_the_clock();
	} else if (argc > 3) {
		give_up_root("speakd", atoi(argv[3]), groups, 2);
	}
	fprintf(stderr, "speakd: listening on port %d as user %d, password file %s (%s)\n", port,
		(int)getuid(), cred_path, have_cred ? "read" : "missing or not usable: nobody is served");

	for (;;) {
		struct timeval wait = { 2, 0 };
		fd_set fds;
		int fd;

		FD_ZERO(&fds);
		FD_SET(lfd, &fds);
		if (select(lfd + 1, &fds, NULL, NULL, &wait) <= 0) {
			playing();	/* collect a player that has finished */
			continue;
		}
		fd = accept(lfd, NULL, NULL);
		if (fd < 0)
			continue;
		if (peer_is_local(fd))
			serve(fd);
		else
			fprintf(stderr, "speakd: refused a client that is not on a local network\n");
		close(fd);
	}
}
