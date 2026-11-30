/*
 * rtspserve: the video chip's "qbox" stream on stdin, served as a standard
 * RTSP stream (H.264 in RTP, carried inside the RTSP connection) with a
 * password.
 *
 *   gstrun 0 "gc6500v4l2src ... ! video/x-qbox,... ! fdsink fd=1" | \
 *       rtspserve <port> <password file> [<user id to run as> [<speak program> [no-hold-back]]]
 *
 * A client such as ffmpeg, VLC, go2rtc or Home Assistant opens
 *   rtsp://<user>:<password>@<camera>:<port>/
 *
 * What it does and does not do:
 *   - RTSP 1.0: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER.
 *   - Video track: H.264, payload type 96, 90 kHz clock. Time stamps are
 *     the chip's own (each qbox carries one), so a player sees true timing.
 *   - Audio track, when the pipeline delivers audio: Opus as the chip encodes
 *     it (16 kHz mono, three 20 ms frames per packet), payload type 97. The
 *     pipeline merges both into the one stream on stdin (a "funnel" element).
 *     Both tracks carry the chip's clock, and sender reports (RTCP) every
 *     five seconds tie the two together so players keep sound and picture
 *     in step. A client may set up the video alone.
 *   - A second, small picture at rtsp://<user>:<password>@<camera>:<port>/sub
 *     while the video chip delivers one (the setting "second-stream", see
 *     native/gstrun.c): the same H.264 and the same sound, the picture at
 *     640 x 360 or 1280 x 720 and a few frames a second. 404 when it is not
 *     switched on.
 *   - Sound against picture: the sound's time stamps are moved earlier by
 *     the setting "sound-advance" (the chip marks sound late), and a sound
 *     packet is sent only when a frame of its moment has gone out (frames
 *     arrive later than the sound of the same moment). See the notes at
 *     SOUND_ADVANCE_DEFAULT below.
 *   - Transport: only RTP inside the RTSP connection ("interleaved", TCP).
 *     A client asking for UDP gets 461 and, like ffmpeg and VLC do, asks
 *     again for TCP. One connection, no extra ports, nothing to open.
 *   - Talking back ("backchannel", the ONVIF way): a client that asks for it
 *     (Require: www.onvif.org/ver20/backchannel in its DESCRIBE) is offered
 *     a third track that it sends to: G.711 telephone sound (A-law or
 *     mu-law, 8 kHz). What arrives is decoded and handed to the "speak"
 *     program (native/speak.c), which plays it through the speaker. One
 *     talker at a time. There is no echo cancelling in it. For when the
 *     video chip's canceller is not running, there is the hold-back: the
 *     one who is talking is not sent the microphone's sound while he talks
 *     and for half a second after (he would only hear himself back from
 *     the speaker); everybody else hears everything. It is on unless the
 *     last argument is "no-hold-back", which the stream script gives when
 *     it has started the pipeline with the canceller.
 *   - Password: HTTP Digest (RFC 2617 without qop). The password itself is
 *     never sent and never stored: the file holds one line
 *         <user>:<32 hex digits>
 *     where the digits are MD5(user ":cloudcam:" password), written by
 *     tools/stream_password.py. With no usable file nobody is served.
 *     The file is read once, at the start (the tool restarts the service).
 *   - Started as root with a user id as third argument, it opens the port,
 *     reads the file, and then gives up root for good before it reads a
 *     single byte from a client. Once it is no longer root it cannot end
 *     the pipeline itself when the chip goes quiet: it just exits, and the
 *     start-up script (native/rtsp-init.sh) ends the rest.
 *   - Only clients on one of the camera's own local networks are served
 *     (same rule as h264serve: the peer must lie in the subnet of the
 *     interface the connection came in on; no address is written down).
 *   - A new player gets nothing until the next key frame, then SPS, PPS and
 *     that frame. A client that cannot take a frame within two seconds is
 *     dropped; the chip is never held up. If the chip sends nothing for 15
 *     seconds the whole process group is ended, so init starts the pipeline
 *     again.
 *
 * A qbox is: 4-byte big-endian size, "qbox", 4 bytes version/flags, 2 bytes
 * sample type, 2 bytes stream id, 4 bytes flags, 8 bytes time stamp (90 kHz),
 * then optionally a "qmed" box (its own 4-byte size first), then the payload:
 * for video (sample type 2) one H.264 access unit with start codes. Prefix
 * NAL units (type 14, the chip's temporal-layer marks) are left out. For
 * audio (sample type 0x18) the payload is 4 bytes packet length, 4 bytes of
 * the encoder's check value, then one Opus packet.
 *
 * Clips. With $STREAM_CLIPS (a directory of this program's user),
 * $STREAM_MOTION (gstrun's motion state file) and $STREAM_SETTINGS (the
 * settings directory): while the setting "record" holds 1 and the motion
 * file says "motion=1", the picture is also written to a file there, from
 * the key frame before the motion began until the motion file says it has
 * ended (gstrun holds motion for ten seconds after the last movement), two
 * minutes a file at most. A clip is plain H.264 with start codes, exactly
 * the stream's own data: nothing is encoded again, and a file that was cut
 * off by a power failure is still good up to there. Its name is
 *     <seconds since 1970 at its start>-<frames>-<milliseconds long>.h264
 * (a file being written ends in ".part"); frames and length together give
 * the frame rate, which the data itself does not carry. No sound. The
 * clips may take as many megabytes as the setting "record-space" says (200
 * without one): the oldest are deleted to make room. The control service
 * lists them and hands them out (native/speakd.c, /clips).
 *
 * Static, glibc; shares native/common.h with speakd. Build: native/build.sh.
 */
#include <dirent.h>
#include <netinet/tcp.h>
#include <signal.h>
#include <stdarg.h>
#include <sys/select.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/wait.h>

#include "common.h"

#define MAXBOX (2 * 1024 * 1024)
#define MAXCLIENTS 6
#define MAXNALS 64
#define PAYLOAD 1400		/* largest RTP payload */
#define REQMAX 4096
#define IDLE_MS 30000		/* a connection that is not playing */
#define MAX_AUTH_FAILS 6

static unsigned char box[MAXBOX];
static unsigned char out[MAXBOX + MAXBOX / 32 + 8192];
static unsigned char sps[256], pps[256];	/* without start codes */
static int sps_len, pps_len;
static unsigned short seq, seq_a;
static unsigned int ssrc, ssrc_a;
/* The second, small picture (the video chip's mux channel 1, when
 * native/gstrun.c has started it): its boxes carry stream id 1 in their
 * header, the stream's own carry 0. It is served to clients that asked for
 * the path /sub, with the same sound. Everything else here (the state file,
 * the key frame kept for a still picture, the clips) is the stream's. */
#define SECOND_PATH "/sub"
#define SECOND_STALE_MS 5000		/* no box of it for this long: it is not there */
static unsigned char sps_b[256], pps_b[256];
static int sps_b_len, pps_b_len;
static unsigned short seq_b;
static unsigned int ssrc_b;
static long long last_second_ms = -100000;
static unsigned long long second_ts;
static unsigned int v2_packets, v2_bytes;
static unsigned long second_frames;
/* Sound against picture (measured 30 Nov 2026 with the infrared filter's
 * click, which the microphone hears at the moment the picture changes; see
 * docs/reports/2026-11-30-sound-and-picture.md):
 *  - the video chip stamps the sound about a tenth of a second late. Its
 *    time stamps are moved earlier here by the setting "sound-advance"
 *    (milliseconds, SOUND_ADVANCE_DEFAULT without one);
 *  - a picture frame arrives here about 0.3 s after the sound of the same
 *    moment (the encoder takes that long). A player that goes by the time
 *    stamps does not mind, one that plays what arrives does. So a sound
 *    packet is held back until a frame of its moment or a later one has
 *    been sent, SOUND_HOLD_MAX_MS at the longest. */
#define SOUND_ADVANCE_DEFAULT 90
#define SOUND_ADVANCE_MAX 500
#define SOUND_HOLD_MAX_MS 600
#define SOUND_QUEUE 32			/* packets of 60 ms: more than the longest hold */
#define SOUND_LOOK_MS 1000		/* how often the setting is read */
static struct held_sound {
	unsigned char pkt[4 + 12 + PAYLOAD];
	unsigned int len;		/* of the Opus data */
	unsigned long long ts;		/* its moment on the chip's 90 kHz clock, after the advance */
	long long came_ms;
} held[SOUND_QUEUE];
static int held_first, held_count;
static long sound_advance = SOUND_ADVANCE_DEFAULT;
static unsigned long frames, keyframes;
static const char *state_path;	/* $STREAM_STATE: where to say who is watching, or NULL */
static const char *keyframe_path;	/* $STREAM_KEYFRAME: where the latest key frame is kept, or NULL */
#define KEYFRAME_EVERY_MS 2000	/* the file is written this often at most */
static long long last_frame_ms, last_audio_ms = -100000, last_report_ms;
static unsigned long long video_ts, audio_ts;	/* the chip's 90 kHz clock, latest of each */
static unsigned long long clock_base_us;	/* wall clock, in microseconds, at chip time 0 */
static unsigned int v_packets, v_bytes, a_packets, a_bytes;
static const char *speak_path = "/bench/speak";
static int talk_fd = -1;		/* pipe to the player while somebody talks */
static pid_t talk_pid;
static int talker = -1;			/* which client */
static long long talk_ms;			/* when the last sound from the talker came */
static int echo_client = -1;		/* who talked last: not sent the microphone while he does */
static int hold_back = 1;		/* 0: the video chip cancels the echo, everybody hears everything */
static unsigned long talk_packets;

/* ---- clips of motion ---- */
static const char *clips_dir;		/* $STREAM_CLIPS, or NULL: no clips */
static const char *motion_path;		/* $STREAM_MOTION */
static const char *settings_dir;	/* $STREAM_SETTINGS */
#define CLIP_GOP_MAX (3 * 1024 * 1024)	/* the frames since the last key frame, kept for a clip's start */
#define CLIP_MS_MAX 120000		/* a clip's greatest length ($STREAM_CLIP_MS: another, for tests) */
#define CLIP_SPACE_DEFAULT 200		/* megabytes for all clips, without a setting */
#define CLIP_SPACE_MIN 20
#define CLIP_SPACE_MAX 400
#define CLIP_HEADROOM (8L * 1024 * 1024)	/* kept free below the limit before a clip is begun */
#define CLIP_MOTION_STALE_S 8		/* a motion file older than this says nothing */
#define CLIP_LOOK_MS 500		/* how often the setting and the motion file are read */
#define CLIP_PAUSE_MS 60000		/* after a write that failed */
static unsigned char gop[CLIP_GOP_MAX];
static size_t gop_len;
static unsigned int gop_frames;
static int gop_good;			/* the buffer starts at a key frame and nothing was left out */
static long long gop_start_ms;		/* when its key frame came */
static int clip_fd = -1;
static unsigned long clip_frames;
static long long clip_start_ms, clip_pause_until;
static time_t clip_start_wall;
static unsigned long clips_made;
static long long clip_ms_max = CLIP_MS_MAX;

static struct client {
	int fd;			/* -1: free */
	int state;		/* 0 connected, 1 set up, 2 playing */
	int sub;		/* asked for the second, small picture */
	int started;		/* has had its first key frame */
	int channel;		/* interleaved channel for video RTP, -1: not set up */
	int achannel;		/* the same for audio */
	int tchannel;		/* the channel this client talks back on, -1: none */
	int fails;
	long long last_ms;
	size_t skip;		/* bytes of client data still to throw away */
	int inlen;
	char in[REQMAX + 1];
	char nonce[33], session[17];
	unsigned long sent;
} clients[MAXCLIENTS];

/* ---- small helpers ---- */

/* For the light and the control service: how many viewers are playing and
 * whether the picture is arriving, as two lines in the file named by
 * $STREAM_STATE. Written at every change and every two seconds, so that a
 * file that is not fresh means this program is not running. */
static void tell_state(long long now)
{
	static long long written_ms = -100000;
	static int told_clients = -1, told_video = -1;
	char tmp[220], text[48];
	int i, playing = 0, video, fd, n;

	if (!state_path)
		return;
	for (i = 0; i < MAXCLIENTS; i++)
		if (clients[i].fd >= 0 && clients[i].state == 2)
			playing++;
	video = frames && now - last_frame_ms < 3000;
	if (playing == told_clients && video == told_video && now - written_ms < 2000)
		return;
	n = snprintf(text, sizeof(text), "clients=%d\nvideo=%d\n", playing, video);
	snprintf(tmp, sizeof(tmp), "%s.new", state_path);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return;
	if (write(fd, text, n) == n && close(fd) == 0 && rename(tmp, state_path) == 0) {
		told_clients = playing;
		told_video = video;
		written_ms = now;
	} else {
		close(fd);
	}
}

static unsigned int be32(const unsigned char *p)
{
	return ((unsigned int)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
}

static int read_full(int fd, unsigned char *p, size_t n)
{
	while (n) {
		ssize_t r = read(fd, p, n);

		if (r == 0)
			return 0;
		if (r < 0) {
			if (errno == EINTR)
				continue;
			return -1;
		}
		p += r;
		n -= r;
	}
	return 1;
}

static void base64(const unsigned char *p, int n, char *o)
{
	static const char t[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	int i;

	for (i = 0; i < n; i += 3) {
		unsigned int v = p[i] << 16 | (i + 1 < n ? p[i + 1] << 8 : 0) | (i + 2 < n ? p[i + 2] : 0);

		*o++ = t[v >> 18];
		*o++ = t[(v >> 12) & 63];
		*o++ = i + 1 < n ? t[(v >> 6) & 63] : '=';
		*o++ = i + 2 < n ? t[v & 63] : '=';
	}
	*o = 0;
}

/* The talker has stopped: closing the pipe lets the player finish and leave. */
static void end_talk(const char *why)
{
	if (talk_fd < 0)
		return;
	close(talk_fd);
	talk_fd = -1;
	fprintf(stderr, "rtspserve: client %d stopped talking (%s; %lu packets played)\n", talker, why, talk_packets);
	talker = -1;
}

static void drop(struct client *c, const char *why)
{
	if (talker == (int)(c - clients))
		end_talk("gone");
	if (echo_client == (int)(c - clients))
		echo_client = -1;
	fprintf(stderr, "rtspserve: client %d closed (%s; %lu bytes of video sent)\n",
		(int)(c - clients), why, c->sent);
	close(c->fd);
	c->fd = -1;
}

static void accept_client(int lfd)
{
	struct timeval tv = { 1, 0 };
	int fd = accept(lfd, NULL, NULL), i, one = 1;
	struct client *c;

	if (fd < 0)
		return;
	if (!peer_is_local(fd)) {
		fprintf(stderr, "rtspserve: refused a client that is not on a local network\n");
		close(fd);
		return;
	}
	for (i = 0; i < MAXCLIENTS; i++)
		if (clients[i].fd < 0)
			break;
	if (i == MAXCLIENTS) {
		close(fd);
		return;
	}
	setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));
	setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
	c = &clients[i];
	memset(c, 0, sizeof(*c));
	c->fd = fd;
	c->channel = c->achannel = c->tchannel = -1;
	c->last_ms = now_ms();
	random_hex(c->nonce, 16);
	random_hex(c->session, 8);
	fprintf(stderr, "rtspserve: client %d connected%s\n", i,
		have_cred ? "" : " (no password file: nobody is served; run tools/stream_password.py)");
}

/* ---- RTSP ---- */

static int authorised(struct client *c, const char *req, const char *method)
{
	char auth[700];

	return digest_ok(header(req, "Authorization", auth, sizeof(auth)), method, c->nonce);
}

static int reply(struct client *c, const char *cseq, const char *status, const char *body, const char *fmt, ...)
{
	char buf[2600];
	va_list ap;
	int n;

	n = snprintf(buf, sizeof(buf), "RTSP/1.0 %s\r\nCSeq: %s\r\nServer: rtspserve\r\n", status, cseq);
	va_start(ap, fmt);
	n += vsnprintf(buf + n, sizeof(buf) - n, fmt, ap);
	va_end(ap);
	if (n < (int)sizeof(buf))
		n += snprintf(buf + n, sizeof(buf) - n, "Content-Length: %d\r\n\r\n%s",
			      body ? (int)strlen(body) : 0, body ? body : "");
	if (n >= (int)sizeof(buf))
		return -1;
	return send_all(c->fd, (unsigned char *)buf, n);
}

/* One complete request (headers only, NUL-terminated). Returns -1 to close. */
/* Does this URL name the second picture? Its path, behind the host, begins
 * with /sub. */
static int names_second(const char *url)
{
	const char *p = strstr(url, "://");
	size_t n = strlen(SECOND_PATH);

	p = p ? strchr(p + 3, '/') : url;
	return p && !strncmp(p, SECOND_PATH, n) && (p[n] == 0 || p[n] == '/' || p[n] == '?');
}

static int handle_request(struct client *c, char *req)
{
	char method[16], url[300], cseq[32], val[300];
	int n = 0;

	if (sscanf(req, "%15s %299s RTSP/1.%*d%n", method, url, &n) != 2 || !n)
		return -1;
	if (!header(req, "CSeq", cseq, sizeof(cseq)) || strspn(cseq, "0123456789") != strlen(cseq) || !cseq[0])
		return -1;

	if (!strcmp(method, "OPTIONS"))
		return reply(c, cseq, "200 OK", NULL,
			     "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n");

	if (!authorised(c, req, method)) {
		if (header(req, "Authorization", val, sizeof(val)) || !have_cred)
			c->fails++;
		if (reply(c, cseq, "401 Unauthorized", NULL,
			  "WWW-Authenticate: Digest realm=\"" REALM "\", nonce=\"%s\"\r\n", c->nonce) < 0)
			return -1;
		return c->fails >= MAX_AUTH_FAILS ? -1 : 0;
	}

	if (!strcmp(method, "DESCRIBE")) {
		char sdp[1400], b64s[360], b64p[360];
		int audio = now_ms() - last_audio_ms < 3000;
		int talk = header(req, "Require", val, sizeof(val)) && strstr(val, "www.onvif.org/ver20/backchannel");
		size_t ul = strlen(url);
		const unsigned char *sp = sps;

		c->sub = names_second(url);
		if (c->sub) {
			/* the second picture is only there while it is switched on */
			if (now_ms() - last_second_ms > SECOND_STALE_MS || sps_b_len < 4 || !pps_b_len)
				return reply(c, cseq, "404 Not Found", NULL, "");
			sp = sps_b;
			base64(sps_b, sps_b_len, b64s);
			base64(pps_b, pps_b_len, b64p);
		} else {
			if (sps_len < 4 || !pps_len)
				return reply(c, cseq, "503 Service Unavailable", NULL, "Retry-After: 2\r\n");
			base64(sps, sps_len, b64s);
			base64(pps, pps_len, b64p);
		}
		snprintf(sdp, sizeof(sdp),
			 "v=0\r\no=- %s 1 IN IP4 0.0.0.0\r\ns=Cloud Cam\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
			 "a=control:*\r\na=range:npt=0-\r\n"
			 "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\n"
			 "a=fmtp:96 packetization-mode=1;profile-level-id=%02x%02x%02x;sprop-parameter-sets=%s,%s\r\n"
			 "a=control:track1\r\n%s%s",
			 c->session, sp[1], sp[2], sp[3], b64s, b64p,
			 audio ? "m=audio 0 RTP/AVP 97\r\na=rtpmap:97 opus/48000/2\r\n"
				 "a=fmtp:97 sprop-stereo=0;stereo=0\r\na=control:track2\r\n" : "",
			 talk ? "m=audio 0 RTP/AVP 8 0\r\na=rtpmap:8 PCMA/8000\r\na=rtpmap:0 PCMU/8000\r\n"
				"a=sendonly\r\na=control:track3\r\n" : "");
		return reply(c, cseq, "200 OK", sdp, "Content-Base: %s%s\r\nContent-Type: application/sdp\r\n",
			     url, ul && url[ul - 1] == '/' ? "" : "/");
	}
	if (!strcmp(method, "SETUP")) {
		const char *p;
		size_t ul = strlen(url);
		int is_audio = ul >= 6 && !strcmp(url + ul - 6, "track2");
		int is_talk = ul >= 6 && !strcmp(url + ul - 6, "track3");
		int a = is_talk ? 4 : is_audio ? 2 : 0, b;

		if (!header(req, "Transport", val, sizeof(val)) || !strstr(val, "RTP/AVP/TCP"))
			return reply(c, cseq, "461 Unsupported Transport", NULL, "");
		/* (a client that sets up without having asked for a description) */
		if (c->state < 1)
			c->sub = names_second(url);
		p = strstr(val, "interleaved=");
		if (p && sscanf(p, "interleaved=%d-%d", &a, &b) < 1)
			a = is_talk ? 4 : is_audio ? 2 : 0;
		if (a < 0 || a > 254)
			a = is_talk ? 4 : is_audio ? 2 : 0;
		if (is_talk)
			c->tchannel = a;
		else if (is_audio)
			c->achannel = a;
		else
			c->channel = a;
		if (c->state < 1)
			c->state = 1;
		return reply(c, cseq, "200 OK", NULL,
			     "Transport: RTP/AVP/TCP;unicast;interleaved=%d-%d;ssrc=%08X\r\nSession: %s;timeout=60\r\n",
			     a, a + 1, is_audio ? ssrc_a : c->sub ? ssrc_b : ssrc, c->session);
	}
	if (!strcmp(method, "PLAY")) {
		if (c->state < 1)
			return reply(c, cseq, "455 Method Not Valid in This State", NULL, "");
		if (reply(c, cseq, "200 OK", NULL, "Session: %s\r\nRange: npt=0.000-\r\n", c->session) < 0)
			return -1;
		if (c->state != 2) {
			c->state = 2;
			c->started = c->channel < 0;	/* without the picture there is no key frame to wait for */
			fprintf(stderr, "rtspserve: client %d playing\n", (int)(c - clients));
		}
		return 0;
	}
	if (!strcmp(method, "TEARDOWN")) {
		reply(c, cseq, "200 OK", NULL, "Session: %s\r\n", c->session);
		return -1;
	}
	if (!strcmp(method, "GET_PARAMETER") || !strcmp(method, "SET_PARAMETER"))
		return reply(c, cseq, "200 OK", NULL, "Session: %s\r\n", c->session);
	return reply(c, cseq, "405 Method Not Allowed", NULL,
		     "Allow: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n");
}

/* G.711: one byte of telephone sound to one 16-bit sample. */
static int from_alaw(unsigned char a)
{
	int t, seg;

	a ^= 0x55;
	t = (a & 0x0f) << 4;
	seg = (a & 0x70) >> 4;
	if (seg == 0)
		t += 8;
	else if (seg == 1)
		t += 0x108;
	else
		t = (t + 0x108) << (seg - 1);
	return (a & 0x80) ? t : -t;
}

static int from_ulaw(unsigned char u)
{
	int t;

	u = ~u;
	t = (((u & 0x0f) << 3) + 0x84) << ((u & 0x70) >> 4);
	return (u & 0x80) ? (0x84 - t) : (t - 0x84);
}

/* Start the player for somebody talking: it reads 8 kHz samples from us. */
static int start_talk(struct client *c)
{
	int p[2];
	pid_t pid;

	if (pipe(p) < 0)
		return -1;
	pid = fork();
	if (pid < 0) {
		close(p[0]);
		close(p[1]);
		return -1;
	}
	if (pid == 0) {
		int fd;

		dup2(p[0], 0);
		for (fd = 3; fd < 64; fd++)	/* not our clients, not the listening socket */
			close(fd);
		execl(speak_path, "speak", "--raw", "8000", "1", "-", (char *)NULL);
		_exit(127);
	}
	close(p[0]);
	fcntl(p[1], F_SETFL, O_NONBLOCK);
	if (talk_pid > 0)
		waitpid(talk_pid, NULL, WNOHANG);
	talk_fd = p[1];
	talk_pid = pid;
	talker = c - clients;
	talk_packets = 0;
	fprintf(stderr, "rtspserve: client %d talking\n", talker);
	return 0;
}

/* One RTP packet on a client's talk channel. */
static void talk_packet(struct client *c, const unsigned char *p, int n)
{
	short pcm[1500];
	int off, type, i, count;

	if (n < 12 || (p[0] >> 6) != 2)
		return;
	off = 12 + 4 * (p[0] & 0x0f);
	if (p[0] & 0x10) {		/* a header extension */
		if (off + 4 > n)
			return;
		off += 4 + 4 * ((p[off + 2] << 8) | p[off + 3]);
	}
	type = p[1] & 0x7f;
	if (off >= n || (type != 8 && type != 0))
		return;
	if (talker >= 0 && talker != (int)(c - clients))
		return;			/* somebody else has the speaker */
	if (talk_fd < 0 && start_talk(c) < 0)
		return;
	count = n - off;
	if (count > (int)(sizeof(pcm) / sizeof(pcm[0])))
		count = sizeof(pcm) / sizeof(pcm[0]);
	for (i = 0; i < count; i++)
		pcm[i] = type == 8 ? from_alaw(p[off + i]) : from_ulaw(p[off + i]);
	/* never wait for the player: what does not fit is dropped */
	if (write(talk_fd, pcm, count * 2) < 0 && errno != EAGAIN && errno != EWOULDBLOCK)
		end_talk("the player went away");
	talk_ms = now_ms();
	echo_client = c - clients;
	talk_packets++;
}

/* Whatever the client has sent: requests, sound to play, and RTCP packets
 * we throw away. */
static void client_input(struct client *c)
{
	ssize_t r = recv(c->fd, c->in + c->inlen, REQMAX - c->inlen, MSG_DONTWAIT);

	if (r == 0 || (r < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
		drop(c, "gone");
		return;
	}
	if (r < 0)
		return;
	c->inlen += r;
	c->last_ms = now_ms();
	for (;;) {
		char *end;
		int used;

		if (c->skip) {
			size_t n = c->skip < (size_t)c->inlen ? c->skip : (size_t)c->inlen;

			memmove(c->in, c->in + n, c->inlen - n);
			c->inlen -= n;
			c->skip -= n;
			if (c->skip)
				return;
		}
		while (c->inlen && (c->in[0] == '\r' || c->in[0] == '\n')) {
			memmove(c->in, c->in + 1, --c->inlen);
		}
		if (!c->inlen)
			return;
		if (c->in[0] == '$') {		/* interleaved packet from the client */
			int len;

			if (c->inlen < 4)
				return;
			len = ((unsigned char)c->in[2] << 8) | (unsigned char)c->in[3];
			if (c->state == 2 && c->tchannel >= 0 && (unsigned char)c->in[1] == c->tchannel &&
			    len <= REQMAX - 4) {
				if (c->inlen < 4 + len)
					return;		/* the rest of it is still to come */
				talk_packet(c, (unsigned char *)c->in + 4, len);
			}
			c->skip = 4 + len;
			continue;
		}
		c->in[c->inlen] = 0;
		if (memchr(c->in, 0, c->inlen)) {
			drop(c, "bad request");
			return;
		}
		end = strstr(c->in, "\r\n\r\n");
		if (!end) {
			if (c->inlen >= REQMAX)
				drop(c, "request too long");
			return;
		}
		used = end + 4 - c->in;
		end[2] = 0;
		{
			char val[32];
			int ret;

			if (header(c->in, "Content-Length", val, sizeof(val)))
				c->skip = strtoul(val, NULL, 10) & 0xffff;
			ret = handle_request(c, c->in);
			if (ret < 0) {
				drop(c, "end of session or refused");
				return;
			}
		}
		memmove(c->in, c->in + used, c->inlen - used);
		c->inlen -= used;
	}
}

/* ---- H.264 to RTP ---- */

static size_t put_packet(size_t o, int channel, int marker, unsigned int ts, unsigned short s,
			 const unsigned char *h, int hlen, const unsigned char *p, size_t n)
{
	size_t len = 12 + hlen + n;

	if (o + 4 + len > sizeof(out))
		return o;
	out[o++] = '$';
	out[o++] = channel;
	out[o++] = len >> 8;
	out[o++] = len;
	out[o++] = 0x80;
	out[o++] = 96 | (marker ? 0x80 : 0);
	out[o++] = s >> 8;
	out[o++] = s;
	out[o++] = ts >> 24;
	out[o++] = ts >> 16;
	out[o++] = ts >> 8;
	out[o++] = ts;
	out[o++] = ssrc >> 24;
	out[o++] = ssrc >> 16;
	out[o++] = ssrc >> 8;
	out[o++] = ssrc;
	if (hlen)
		memcpy(out + o, h, hlen);
	o += hlen;
	memcpy(out + o, p, n);
	return o + n;
}

/* One NAL unit as one packet or as FU-A pieces. *s is the next sequence number. */
static size_t put_nal(size_t o, int channel, int last, unsigned int ts, unsigned short *s,
		      const unsigned char *nal, size_t n)
{
	unsigned char fu[2];
	size_t pos = 1;

	if (n <= PAYLOAD)
		return put_packet(o, channel, last, ts, (*s)++, NULL, 0, nal, n);
	fu[0] = (nal[0] & 0xe0) | 28;
	while (pos < n) {
		size_t chunk = n - pos > PAYLOAD - 2 ? PAYLOAD - 2 : n - pos;

		fu[1] = (nal[0] & 0x1f) | (pos == 1 ? 0x80 : 0) | (pos + chunk == n ? 0x40 : 0);
		o = put_packet(o, channel, last && pos + chunk == n, ts, (*s)++, fu, 2, nal + pos, chunk);
		pos += chunk;
	}
	return o;
}

/* For a still picture without a stream: the latest key frame as a small
 * H.264 file (parameter sets, then the frame, each unit behind a start code)
 * in the file named by $STREAM_KEYFRAME. Any H.264 decoder turns it into a
 * picture; the control service hands it out (native/speakd.c, GET /snapshot).
 * A key frame comes about once a second; the file is written every two
 * seconds at most, beside its name first and then moved there. */
static void keep_keyframe(const unsigned char **nal, const size_t *len, int count, long long now)
{
	static const unsigned char code[4] = { 0, 0, 0, 1 };
	static long long written_ms = -100000;
	char tmp[220];
	int fd, i, ok;

	if (!keyframe_path || !sps_len || !pps_len || now - written_ms < KEYFRAME_EVERY_MS)
		return;
	snprintf(tmp, sizeof(tmp), "%s.new", keyframe_path);
	fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0)
		return;
	ok = write(fd, code, 4) == 4 && write(fd, sps, sps_len) == sps_len && write(fd, code, 4) == 4 &&
	     write(fd, pps, pps_len) == pps_len;
	for (i = 0; ok && i < count; i++) {
		int type = nal[i][0] & 0x1f;

		if (type == 7 || type == 8)	/* written already */
			continue;
		ok = write(fd, code, 4) == 4 && write(fd, nal[i], len[i]) == (ssize_t)len[i];
	}
	if (close(fd) == 0 && ok && rename(tmp, keyframe_path) == 0)
		written_ms = now;
}

/* The number in a small file, or the fallback. */
static long file_number(const char *dir, const char *name, long fallback)
{
	char path[300], text[16];
	char *end;
	long v;
	int fd, n;

	snprintf(path, sizeof(path), "%s/%s", dir, name);
	fd = open(path, O_RDONLY);
	if (fd < 0)
		return fallback;
	n = read(fd, text, sizeof(text) - 1);
	close(fd);
	if (n <= 0)
		return fallback;
	text[n] = 0;
	v = strtol(text, &end, 10);
	return end == text ? fallback : v;
}

/* Is a clip wanted now: recording switched on, and the motion file fresh
 * and saying "motion=1"? Looked up twice a second at most. */
static int clip_wanted(long long now)
{
	static long long looked_ms = -100000;
	static int wanted;
	char text[128];
	struct stat st;
	int fd, n;

	if (now - looked_ms < CLIP_LOOK_MS)
		return wanted;
	looked_ms = now;
	wanted = 0;
	if (!settings_dir || !motion_path || file_number(settings_dir, "record", 0) != 1)
		return 0;
	fd = open(motion_path, O_RDONLY);
	if (fd < 0)
		return 0;
	if (fstat(fd, &st) == 0 && time(NULL) - st.st_mtime <= CLIP_MOTION_STALE_S &&
	    (n = read(fd, text, sizeof(text) - 1)) > 0) {
		text[n] = 0;
		wanted = strstr(text, "motion=1") != NULL;
	}
	close(fd);
	return wanted;
}

/* Is this the name of a finished clip? <digits>-<digits>-<digits>.h264 */
static int clip_name(const char *name)
{
	int part, digits;

	for (part = 0; part < 3; part++) {
		for (digits = 0; *name >= '0' && *name <= '9'; name++)
			digits++;
		if (!digits || digits > 10 || *name != (part < 2 ? '-' : '.'))
			return 0;
		name++;
	}
	return !strcmp(name, "h264");
}

/* Delete the oldest clips until what is left is under the limit with some
 * room to spare. With only_parts = 1 only files left over from a write that was
 * cut off (".part") are removed. A name's first number is its start, and
 * all have ten digits, so the smallest name is the oldest clip. */
static void clips_make_room(int only_parts)
{
	long limit = file_number(settings_dir ? settings_dir : "/", "record-space", CLIP_SPACE_DEFAULT);
	int round;

	if (limit < CLIP_SPACE_MIN || limit > CLIP_SPACE_MAX)
		limit = CLIP_SPACE_DEFAULT;
	for (round = 0; round < 4000; round++) {
		char oldest[64] = "", path[400];
		long long total = 0;
		struct dirent *e;
		DIR *d = opendir(clips_dir);

		if (!d)
			return;
		while ((e = readdir(d)) != NULL) {
			size_t n = strlen(e->d_name);
			struct stat st;

			if (n > 5 && n < sizeof(oldest) && !strcmp(e->d_name + n - 5, ".part")) {
				snprintf(path, sizeof(path), "%s/%s", clips_dir, e->d_name);
				unlink(path);
				continue;
			}
			if (only_parts || n >= sizeof(oldest) || !clip_name(e->d_name))
				continue;
			snprintf(path, sizeof(path), "%s/%s", clips_dir, e->d_name);
			if (lstat(path, &st) < 0 || !S_ISREG(st.st_mode))
				continue;
			total += st.st_size;
			if (!oldest[0] || strcmp(e->d_name, oldest) < 0)
				strcpy(oldest, e->d_name);
		}
		closedir(d);
		if (only_parts || !oldest[0] || total + CLIP_HEADROOM <= limit * 1024LL * 1024)
			return;
		snprintf(path, sizeof(path), "%s/%s", clips_dir, oldest);
		if (unlink(path) < 0)
			return;
	}
}

/* End the clip that is being written: give it its name, or throw it away. */
static void clip_close(long long now, int keep)
{
	char part[300], name[300];

	if (clip_fd < 0)
		return;
	snprintf(part, sizeof(part), "%s/%010ld.part", clips_dir, (long)clip_start_wall);
	if (close(clip_fd) < 0)
		keep = 0;
	clip_fd = -1;
	if (keep && clip_frames) {
		snprintf(name, sizeof(name), "%s/%010ld-%lu-%lld.h264", clips_dir, (long)clip_start_wall, clip_frames,
			 now - clip_start_ms);
		if (rename(part, name) == 0) {
			clips_made++;
			return;
		}
	}
	unlink(part);
}

/* One frame for the clips: kept as the start of a possible clip, and
 * written to the clip that is running. unit is the frame with start codes,
 * a key frame with its parameter sets in front. */
static void clip_frame(const unsigned char *unit, size_t n, int key, long long now)
{
	int wanted;

	if (key) {
		gop_len = 0;
		gop_frames = 0;
		gop_good = 1;
		gop_start_ms = now;
	}
	if (gop_good && gop_len + n <= sizeof(gop)) {
		memcpy(gop + gop_len, unit, n);
		gop_len += n;
		gop_frames++;
	} else {
		gop_good = 0;
	}
	wanted = now >= clip_pause_until && clip_wanted(now);
	if (clip_fd >= 0 && (!wanted || (key && now - clip_start_ms >= clip_ms_max)))
		clip_close(now, 1);
	if (clip_fd >= 0) {
		if (write(clip_fd, unit, n) != (ssize_t)n) {
			fprintf(stderr, "rtspserve: a clip could not be written; no clips for a minute\n");
			clip_close(now, 0);
			clip_pause_until = now + CLIP_PAUSE_MS;
		} else {
			clip_frames++;
		}
		return;
	}
	if (wanted && gop_good) {
		char part[300];

		clips_make_room(0);
		clip_start_wall = time(NULL);
		clip_start_ms = now;
		snprintf(part, sizeof(part), "%s/%010ld.part", clips_dir, (long)clip_start_wall);
		clip_fd = open(part, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0640);
		if (clip_fd < 0 || write(clip_fd, gop, gop_len) != (ssize_t)gop_len) {
			fprintf(stderr, "rtspserve: a clip could not be begun; no clips for a minute\n");
			clip_close(now, 0);
			clip_pause_until = now + CLIP_PAUSE_MS;
			return;
		}
		clip_frames = gop_frames;
		/* the frames since the key frame are part of the clip: its length counts from there */
		clip_start_ms = gop_start_ms;
	}
}

/* The frame's units behind start codes, in out[] behind what is there
 * already (at o); a key frame gets its parameter sets first. Returns the
 * length, 0 when it does not fit. */
static size_t annexb(size_t o, const unsigned char **nal, const size_t *len, int count, int key)
{
	static const unsigned char code[4] = { 0, 0, 0, 1 };
	size_t at = o;
	int i;

	if (key) {
		if (at + 8 + sps_len + pps_len > sizeof(out))
			return 0;
		memcpy(out + at, code, 4);
		memcpy(out + at + 4, sps, sps_len);
		at += 4 + sps_len;
		memcpy(out + at, code, 4);
		memcpy(out + at + 4, pps, pps_len);
		at += 4 + pps_len;
	}
	for (i = 0; i < count; i++) {
		int type = nal[i][0] & 0x1f;

		if (key && (type == 7 || type == 8))
			continue;
		if (at + 4 + len[i] > sizeof(out))
			return 0;
		memcpy(out + at, code, 4);
		memcpy(out + at + 4, nal[i], len[i]);
		at += 4 + len[i];
	}
	return at - o;
}

/* Split the access unit at its start codes; note SPS and PPS; leave out type 14. */
static int split(const unsigned char *p, size_t n, const unsigned char **nal, size_t *len, int *is_key, int second)
{
	unsigned char *sps_to = second ? sps_b : sps, *pps_to = second ? pps_b : pps;
	int *sps_n = second ? &sps_b_len : &sps_len, *pps_n = second ? &pps_b_len : &pps_len;
	size_t i = 0, start = 0;
	int count = 0, have = 0;

	*is_key = 0;
	for (;; i++) {
		int at_code = i + 3 <= n && p[i] == 0 && p[i + 1] == 0 && p[i + 2] == 1;

		if (at_code || i >= n) {
			if (have) {
				size_t l = i - start;

				while (l && p[start + l - 1] == 0)	/* zeros before the next start code */
					l--;
				if (l) {
					int type = p[start] & 0x1f;

					if (type == 5)
						*is_key = 1;
					if (type == 7 && l <= sizeof(sps)) {
						memcpy(sps_to, p + start, l);
						*sps_n = l;
					}
					if (type == 8 && l <= sizeof(pps)) {
						memcpy(pps_to, p + start, l);
						*pps_n = l;
					}
					if (type != 14 && count < MAXNALS) {
						nal[count] = p + start;
						len[count++] = l;
					}
				}
			}
			if (i >= n)
				break;
			start = i + 3;
			have = 1;
			i += 2;
		}
	}
	return count;
}

static unsigned long long be64(const unsigned char *p)
{
	return ((unsigned long long)be32(p) << 32) | be32(p + 4);
}

/* One held sound packet to every playing client that asked for sound. */
static void sound_send(struct held_sound *h)
{
	int i;

	for (i = 0; i < MAXCLIENTS; i++) {
		struct client *c = &clients[i];

		if (c->fd < 0 || c->state != 2 || c->achannel < 0 || !c->started)
			continue;
		if (hold_back && i == echo_client && last_audio_ms - talk_ms < 500)
			continue;	/* his own voice, coming back from the speaker */
		h->pkt[1] = c->achannel;
		if (send_all(c->fd, h->pkt, 16 + h->len))
			drop(c, "too slow or gone");
		else
			c->sent += 16 + h->len;
	}
	audio_ts = h->ts;
	a_packets++;
	a_bytes += h->len;
}

/* Send the held sound whose moment the picture has reached, and what has
 * waited long enough whatever the picture does. */
static void sound_release(long long now)
{
	while (held_count) {
		struct held_sound *h = &held[held_first];

		if (h->ts > video_ts && now - h->came_ms < SOUND_HOLD_MAX_MS)
			break;
		sound_send(h);
		held_first = (held_first + 1) % SOUND_QUEUE;
		held_count--;
	}
}

/* One audio qbox: one Opus packet, kept until the picture has caught up. */
static void audio_box(unsigned int size)
{
	static long long looked_ms = -100000;
	struct held_sound *h;
	unsigned char *pkt;
	unsigned long long moment;
	unsigned int off = 28, len, ts;

	if (off + 8 <= size && !memcmp(box + off + 4, "qmed", 4))
		off += be32(box + off);
	if (off + 8 >= size)
		return;
	len = be32(box + off);
	if (!len || len > size - off - 8 || len > PAYLOAD)
		return;
	last_audio_ms = now_ms();
	if (settings_dir && last_audio_ms - looked_ms >= SOUND_LOOK_MS) {
		long v = file_number(settings_dir, "sound-advance", SOUND_ADVANCE_DEFAULT);

		looked_ms = last_audio_ms;
		sound_advance = v < 0 || v > SOUND_ADVANCE_MAX ? SOUND_ADVANCE_DEFAULT : v;
	}
	moment = be64(box + 20);
	moment = moment > (unsigned long long)sound_advance * 90 ? moment - sound_advance * 90 : 0;
	if (held_count == SOUND_QUEUE) {	/* cannot be: the oldest goes out to make room */
		sound_send(&held[held_first]);
		held_first = (held_first + 1) % SOUND_QUEUE;
		held_count--;
	}
	h = &held[(held_first + held_count) % SOUND_QUEUE];
	pkt = h->pkt;
	h->len = len;
	h->ts = moment;
	h->came_ms = last_audio_ms;
	ts = (unsigned int)(moment * 8 / 15);		/* 90 kHz to Opus's 48 kHz */
	pkt[0] = '$';
	pkt[2] = (12 + len) >> 8;
	pkt[3] = 12 + len;
	pkt[4] = 0x80;
	pkt[5] = 97;
	pkt[6] = seq_a >> 8;
	pkt[7] = seq_a;
	pkt[8] = ts >> 24;
	pkt[9] = ts >> 16;
	pkt[10] = ts >> 8;
	pkt[11] = ts;
	pkt[12] = ssrc_a >> 24;
	pkt[13] = ssrc_a >> 16;
	pkt[14] = ssrc_a >> 8;
	pkt[15] = ssrc_a;
	memcpy(pkt + 16, box + off + 8, len);
	seq_a++;
	held_count++;
	sound_release(last_audio_ms);
}

/* A sender report: this RTP time stamp of this track is that wall-clock time. */
static int send_report(struct client *c, int channel, unsigned int id, unsigned long long chip_ts,
		       unsigned int rtp_ts, unsigned int packets, unsigned int bytes)
{
	unsigned long long us = clock_base_us + chip_ts * 100 / 9;
	unsigned int sec = (unsigned int)(us / 1000000) + 2208988800u;	/* 1900 epoch */
	unsigned int frac = (unsigned int)(((us % 1000000) << 32) / 1000000);
	unsigned int w[7] = { 0x80c80006, id, sec, frac, rtp_ts, packets, bytes };
	unsigned char pkt[4 + 28];
	int i;

	pkt[0] = '$';
	pkt[1] = channel;
	pkt[2] = 0;
	pkt[3] = 28;
	for (i = 0; i < 7; i++) {
		pkt[4 + 4 * i] = w[i] >> 24;
		pkt[5 + 4 * i] = w[i] >> 16;
		pkt[6 + 4 * i] = w[i] >> 8;
		pkt[7 + 4 * i] = w[i];
	}
	return send_all(c->fd, pkt, sizeof(pkt));
}

static void send_reports(void)
{
	int i;

	for (i = 0; i < MAXCLIENTS; i++) {
		struct client *c = &clients[i];
		int bad = 0;

		if (c->fd < 0 || c->state != 2 || !c->started)
			continue;
		if (c->channel >= 0 && c->sub && second_ts)
			bad = send_report(c, c->channel + 1, ssrc_b, second_ts, (unsigned int)second_ts, v2_packets,
					  v2_bytes);
		else if (c->channel >= 0 && !c->sub && video_ts)
			bad = send_report(c, c->channel + 1, ssrc, video_ts, (unsigned int)video_ts, v_packets, v_bytes);
		if (!bad && c->achannel >= 0 && audio_ts)
			bad = send_report(c, c->achannel + 1, ssrc_a, audio_ts, (unsigned int)(audio_ts * 8 / 15),
					  a_packets, a_bytes);
		if (bad)
			drop(c, "too slow or gone");
	}
}

int main(int argc, char **argv)
{
	struct sockaddr_in a;
	int lfd, i, one = 1, port = argc > 1 ? atoi(argv[1]) : 8554;
	char hex[33];

	cred_path = argc > 2 ? argv[2] : "/data/bench/rtsp.conf";
	md5_self_test("rtspserve");
	signal(SIGPIPE, SIG_IGN);
	for (i = 0; i < MAXCLIENTS; i++)
		clients[i].fd = -1;
	random_hex(hex, 4);
	ssrc = strtoul(hex, NULL, 16);
	random_hex(hex, 2);
	seq = strtoul(hex, NULL, 16);
	random_hex(hex, 4);
	ssrc_a = strtoul(hex, NULL, 16) ^ 1;
	if (ssrc_a == ssrc)
		ssrc_a ^= 2;
	random_hex(hex, 2);
	seq_a = strtoul(hex, NULL, 16);
	random_hex(hex, 4);
	ssrc_b = strtoul(hex, NULL, 16) ^ 4;
	if (ssrc_b == ssrc || ssrc_b == ssrc_a)
		ssrc_b ^= 8;
	random_hex(hex, 2);
	seq_b = strtoul(hex, NULL, 16);
	load_credentials();
	lfd = socket(AF_INET, SOCK_STREAM, 0);
	setsockopt(lfd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&a, 0, sizeof(a));
	a.sin_family = AF_INET;
	a.sin_port = htons(port);
	if (bind(lfd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(lfd, 4) < 0) {
		perror("rtspserve: listen");
		return 1;
	}
	fcntl(lfd, F_SETFL, O_NONBLOCK);
	/* Everything that needs root is done: the port is open and the password
	 * file is read. From here on run as the given unprivileged user, so a
	 * fault in the code that reads what clients send cannot reach anything
	 * else on the camera. Group 3003 is what Amazon's kernel wants for
	 * network sockets. */
	if (argc > 4)
		speak_path = argv[4];
	if (argc > 5 && !strcmp(argv[5], "no-hold-back"))
		hold_back = 0;
	if (argc > 3) {
		static const gid_t groups[] = { 3003, 1005 };	/* inet; audio, for the player we start */

		give_up_root("rtspserve", atoi(argv[3]), groups, 2);
	}
	fprintf(stderr, "rtspserve: listening on port %d as user %d, password file %s (%s)\n", port,
		(int)getuid(), cred_path, have_cred ? "read" : "missing or not usable: nobody is served");
	last_frame_ms = now_ms();
	state_path = getenv("STREAM_STATE");
	if (state_path && (!*state_path || strlen(state_path) > 200))
		state_path = NULL;
	keyframe_path = getenv("STREAM_KEYFRAME");
	if (keyframe_path && (!*keyframe_path || strlen(keyframe_path) > 200))
		keyframe_path = NULL;
	clips_dir = getenv("STREAM_CLIPS");
	motion_path = getenv("STREAM_MOTION");
	settings_dir = getenv("STREAM_SETTINGS");
	if (clips_dir && (!*clips_dir || strlen(clips_dir) > 200 || !motion_path || strlen(motion_path) > 200 ||
			  !settings_dir || strlen(settings_dir) > 200))
		clips_dir = NULL;
	if (clips_dir)
		clips_make_room(1);	/* what a clip cut off by a restart left behind */
	if (getenv("STREAM_CLIP_MS") && atoi(getenv("STREAM_CLIP_MS")) >= 1000)
		clip_ms_max = atoi(getenv("STREAM_CLIP_MS"));

	for (;;) {
		const unsigned char *nal[MAXNALS];
		size_t len[MAXNALS], o;
		unsigned int size, off, ts;
		unsigned short s;
		int key, r, count, second, maxfd = lfd;
		struct timeval wait = { 1, 0 };
		long long now;
		fd_set fds;

		FD_ZERO(&fds);
		FD_SET(0, &fds);
		FD_SET(lfd, &fds);
		for (i = 0; i < MAXCLIENTS; i++)
			if (clients[i].fd >= 0) {
				FD_SET(clients[i].fd, &fds);
				if (clients[i].fd > maxfd)
					maxfd = clients[i].fd;
			}
		r = select(maxfd + 1, &fds, NULL, NULL, &wait);
		if (r < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		now = now_ms();
		tell_state(now);
		if (talk_fd >= 0 && now - talk_ms > 2000)
			end_talk("silent for two seconds");
		if (talk_pid > 0 && talk_fd < 0 && waitpid(talk_pid, NULL, WNOHANG) != 0)
			talk_pid = 0;
		/* 60 s for the chip to start, 15 s between frames after that */
		if (now - last_frame_ms > (frames ? 15000 : 60000)) {
			fprintf(stderr, "rtspserve: no data from the chip, ending the pipeline\n");
			kill(0, SIGTERM);
			return 1;
		}
		for (i = 0; i < MAXCLIENTS; i++) {
			struct client *c = &clients[i];

			if (c->fd < 0)
				continue;
			if (r > 0 && FD_ISSET(c->fd, &fds))
				client_input(c);
			if (c->fd >= 0 && c->state != 2 && now - c->last_ms > IDLE_MS)
				drop(c, "idle");
		}
		if (r == 0)
			continue;
		if (FD_ISSET(lfd, &fds))
			accept_client(lfd);
		if (!FD_ISSET(0, &fds))
			continue;

		r = read_full(0, box, 8);
		if (r <= 0)
			break;
		size = be32(box);
		if (memcmp(box + 4, "qbox", 4) || size < 28 || size > MAXBOX) {
			fprintf(stderr, "rtspserve: lost the box framing (size %u)\n", size);
			return 1;
		}
		if (read_full(0, box + 8, size - 8) <= 0)
			break;
		if (!clock_base_us) {
			struct timespec rt;

			clock_gettime(CLOCK_REALTIME, &rt);
			clock_base_us = (unsigned long long)rt.tv_sec * 1000000 + rt.tv_nsec / 1000
					- be64(box + 20) * 100 / 9;
		}
		if (box[12] == 0 && box[13] == 0x18) {	/* sample type 0x18: Opus audio */
			audio_box(size);
			continue;
		}
		if (box[12] != 0 || box[13] != 2)	/* sample type 2: H.264 */
			continue;
		/* stream id 0: the stream. 1: the second, small picture. Any other
		 * is not ours to serve. */
		if (box[14] != 0 || box[15] > 1)
			continue;
		second = box[15];
		ts = be32(box + 24);			/* low half of the 90 kHz time stamp */
		off = 28;
		if (off + 8 <= size && !memcmp(box + off + 4, "qmed", 4))
			off += be32(box + off);
		if (off >= size)
			continue;
		count = split(box + off, size - off, nal, len, &key, second);
		if (second) {
			second_ts = be64(box + 20);
			second_frames++;
			last_second_ms = now_ms();
		} else {
			video_ts = be64(box + 20);
			frames++;
			keyframes += key;
			last_frame_ms = now_ms();
		}
		if (!count)
			continue;
		if (key && !second)
			keep_keyframe(nal, len, count, last_frame_ms);

		/* The frame once, as interleaved RTP packets on channel 0; the
		 * channel byte is set per client when sending. */
		s = second ? seq_b : seq;
		o = 0;
		for (i = 0; i < count; i++)
			o = put_nal(o, 0, i == count - 1, ts, &s, nal[i], len[i]);
		for (i = 0; i < MAXCLIENTS; i++) {
			struct client *c = &clients[i];
			int bad = 0;
			size_t q;

			if (c->fd < 0 || c->state != 2 || c->channel < 0 || c->sub != second)
				continue;
			if (!c->started) {
				unsigned short ps = (second ? seq_b : seq) - 2;
				size_t po;

				if (!key || (second ? !sps_b_len || !pps_b_len : !sps_len || !pps_len))
					continue;
				/* SPS and PPS first, numbered just before this frame; the
				 * key frame may not carry them itself, and twice does no harm.
				 * Built in out[] behind the frame. */
				po = put_nal(o, c->channel, 0, ts, &ps, second ? sps_b : sps, second ? sps_b_len : sps_len);
				po = put_nal(po, c->channel, 0, ts, &ps, second ? pps_b : pps, second ? pps_b_len : pps_len);
				bad = send_all(c->fd, out + o, po - o);
				c->started = 1;
			}
			/* set this client's channel in every packet of the frame */
			for (q = 0; q + 4 <= o; q += 4 + ((out[q + 2] << 8) | out[q + 3]))
				out[q + 1] = c->channel;
			if (!bad)
				bad = send_all(c->fd, out, o);
			if (bad)
				drop(c, "too slow or gone");
			else
				c->sent += o;
		}
		if (second) {
			v2_packets += (unsigned short)(s - seq_b);
			v2_bytes += o;
			seq_b = s;
			continue;
		}
		sound_release(last_frame_ms);
		if (clips_dir && sps_len && pps_len) {
			size_t n = annexb(o, nal, len, count, key);

			if (n)
				clip_frame(out + o, n, key, last_frame_ms);
			else
				gop_good = 0;
		}
		v_packets += (unsigned short)(s - seq);
		v_bytes += o;
		seq = s;
		if (last_frame_ms - last_report_ms > 5000) {
			last_report_ms = last_frame_ms;
			send_reports();
		}
	}
	clip_close(now_ms(), 1);
	fprintf(stderr, "rtspserve: input ended after %lu frames (%lu key frames), %lu of the second picture, %lu clips\n",
		frames, keyframes, second_frames, clips_made);
	return 0;
}
