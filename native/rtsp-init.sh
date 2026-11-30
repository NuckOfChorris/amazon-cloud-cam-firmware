#!/system/bin/sh
# Started by init from our own ramdisk (service "benchstream" in
# init.mt7628.rc, see tools/make_bootimg.py --wifi). Starts the video chip
# and serves its H.264 as RTSP on TCP port 8554, with the password stored by
# tools/stream_password.py in /data/bench/rtsp.conf. Without that file nobody
# is served. When either half ends, everything ends, and init starts this
# script again.
#
# Night vision is Amazon's own element (gc6500nightvision) in automatic mode:
# it reads the light sensor and switches the infrared LEDs, the filter and
# the sensor settings. gstrun gives it the light sensor calibration, which
# the kernel does not expose on this camera (see native/gstrun.c). Day or
# night can be forced while the stream runs: gstrun follows the number in
# /data/bench/settings/night-vision (0 automatic, 1 day, 2 night), which the
# control service writes (native/speakd.c, PUT /night-vision).
#
# The infrared LEDs' brightness is the element's own business too, unless
# /data/bench/settings/ir-fixed holds 1: then gstrun holds them at the
# percentage in /data/bench/settings/ir-level whenever it is night (0 is
# off). Both files are written by the control service (PUT /ir-fixed,
# PUT /ir-level).
#
# Sound is the chip's own Opus stream (16 kHz mono) from its second audio
# device. A funnel element puts picture and sound, each in the chip's qbox
# framing, one whole box at a time into the one pipe; rtspserve tells them
# apart by the box type.
#
# rtspserve opens the port and reads the password file as root, then runs as
# user 9999 ("nobody"). Everything written goes to /tmp, which is RAM; the
# two logs are opened for appending, so that watchd can cut them back when
# they grow (native/watchd.c).
export HOME=/tmp
export GST_REGISTRY=/tmp/gst-registry.bin
# Amazon's night vision element writes a line for every reading of the light
# sensor that fails, and with the motion detector running about one in ten
# does: 2 MB a day into the RAM disk. Its messages are switched off; errors
# that end the pipeline still reach gstrun as messages and are logged by it.
export GST_DEBUG=gc6500nightvision:0
# Privacy (the control service's PUT /privacy): while the setting says 1, no
# pipeline is started, so nothing reads the picture or the microphone and the
# stream's port is closed. gstrun ends a running pipeline when it sees the
# setting; here the start waits until it is taken back.
P=0
while [ "$(cat /data/bench/settings/privacy 2> /dev/null)" = 1 ]; do
	[ $P = 0 ] && echo "privacy: no pipeline is started" > /tmp/stream-mode.log
	P=1
	sleep 1
done
rm -f $GST_REGISTRY
cd /tmp
# How often the pipeline has been started since the camera was (for the
# control service's GET /health: a number that keeps growing says that
# something is not well).
N=$(cat /tmp/stream-starts 2> /dev/null)
case "$N" in "" | *[!0-9]*) N=0 ;; esac
echo $((N + 1)) > /tmp/stream-starts
chmod 644 /tmp/stream-starts
VIDEO="gc6500v4l2src device=/dev/video0 name=VideoSrc buffers=9 sensor-framerate=30 change-isp-framerate=true keyframe-max-dist=30 ! video/x-qbox,width=1920,height=1080,framerate=30/1 ! gc6500nightvision name=NightVision"
# Echo cancelling. The video chip can take the speaker's sound out of the
# microphone's (aec=true), but then the microphone runs on the clock of the
# speaker's bus and stops when that stops. So the canceller is asked for only
# when that bus is seen running at 16 kHz, which is spkbus's work
# (native/bus-init.sh): up to 25 seconds are given for it to appear. Without
# it the stream starts as before, and rtspserve holds the microphone back
# from whoever is talking instead. /data/bench/settings/echo-cancel with 0
# in it switches the canceller off; /data/bench/settings/hold-back with 1
# keeps the hold-back on even with the canceller.
AEC=
HOLD=hold-back
E=1
[ -s /data/bench/settings/echo-cancel ] && E=$(cat /data/bench/settings/echo-cancel)
if [ "$E" != 0 ]; then
	S=/proc/asound/card0/pcm0p/sub0
	n=0
	while [ $n -lt 25 ]; do
		a=$(grep hw_ptr $S/status 2> /dev/null)
		sleep 1
		b=$(grep hw_ptr $S/status 2> /dev/null)
		if [ -n "$a" ] && [ "$a" != "$b" ] && grep -q "rate: 16000 " $S/hw_params 2> /dev/null; then
			AEC="aec=true"
			HOLD=no-hold-back
			break
		fi
		n=$((n + 1))
	done
fi
[ -s /data/bench/settings/hold-back ] && [ "$(cat /data/bench/settings/hold-back)" = 1 ] && HOLD=hold-back
echo "echo canceller: ${AEC:-off}; $HOLD" > /tmp/stream-mode.log
AUDIO="gc6500alsasrc device=hw:1,1 name=AudioSrc $AEC ! audio/x-qbox,rate=16000,channels=1"
# Motion. Amazon's own detector (the element "motiondetect") reads the video
# chip's second output, /dev/video1: for every frame the chip's analysis of
# the picture, not the picture. It decides by itself whether something
# moves; gstrun reads its records and writes /tmp/motion/state, which the control
# service reports (native/gstrun.c, native/speakd.c). The sensitivity (0 to
# 100; 0 is off) is the number in /data/bench/settings/motion-sensitivity.
# The queue in front of it holds four frames at most and drops the oldest:
# a frame of analysis is 146 kB.
MOTION="gc6500v4l2src device=/dev/video1 name=MotionSrc buffers=13 sensor-framerate=30 ! video/x-qbox,width=1920,height=1080,framerate=30/1 ! queue max-size-buffers=4 max-size-bytes=0 max-size-time=0 leaky=2 ! motiondetect name=Motion output-mode=0 ! fakesink name=MotionSink sync=false async=false"
# Sounds. Amazon's own detector (the element "audiodetect", Audio Analytic's
# library) reads the microphone's plain sound from the chip's first audio
# device, beside the Opus stream from the second, as in Amazon's firmware
# (the pipeline description is theirs). It is only put into the pipeline
# when one of the five kinds of sound is wanted
# (/data/bench/settings/sound-baby-cry, sound-dog-bark, sound-glass-break,
# sound-smoke-alarm, sound-anomaly: 1). Which kinds it listens for, and what
# it hears, is gstrun's work: it tells the detector before the pipeline
# starts, writes /tmp/motion/sound, and ends the pipeline whenever one of
# the five settings changes, so that it is built anew here. (The detector
# does not take a change while it runs: see native/gstrun.c.)
SOUND=
for k in baby-cry dog-bark glass-break smoke-alarm anomaly; do
	[ "$(cat /data/bench/settings/sound-$k 2> /dev/null)" = 1 ] && SOUND="gc6500alsasrc device=hw:1,0 period-time=128000 pool-max-size=64 ! audiodetect name=Sound aa-config-path=/system/etc/audioanalytic/config.json ! fakesink name=SoundSink sync=false async=false"
done
PIPE="funnel name=Mix ! fdsink fd=1  $VIDEO ! Mix.  $AUDIO ! Mix.  $MOTION  $SOUND"
# The microphone volume. The chip starts with "Mic Capture Volume" at 6 of 12
# (18 dB), which leaves speech across a room very quiet; 10 (30 dB) puts
# speech close to the camera near -10 dB and a quiet room near -65 dB. The
# chip is set up afresh each time the pipeline starts, so this waits for the
# pipeline to say it is playing and then sets it. Another value, 0 to 12,
# can be put in /data/bench/settings/mic-volume.
rm -f /tmp/gst.log /tmp/rtsp.log
(
	n=0
	while [ $n -lt 60 ] && ! grep -q "set PLAYING" /tmp/gst.log 2> /dev/null; do
		sleep 1
		n=$((n + 1))
	done
	sleep 2
	V=10
	[ -s /data/bench/settings/mic-volume ] && V=$(cat /data/bench/settings/mic-volume)
	case "$V" in [0-9]|1[0-2]) ;; *) V=10 ;; esac
	/bench/mixer 1 2 $V > /tmp/mixer.log 2>&1
) &
# Where rtspserve says who is watching (for the light, native/ledd.c, and for
# the control service): a directory in RAM that the unprivileged user owns.
mkdir -p /tmp/state
chown 9999:9999 /tmp/state
chmod 755 /tmp/state
# Where gstrun, which is root, says whether something moves: a directory of
# root's own. (Not /tmp/state: a file that root writes must not lie in a
# directory another user can put a link into.)
mkdir -p /tmp/motion
chown root:root /tmp/motion
chmod 755 /tmp/motion
/bench/gstrun 0 "$PIPE" NightVision override-state /data/bench/settings/night-vision /data/bench/settings/ir-fixed /data/bench/settings/ir-level /data/bench/settings/motion-sensitivity /tmp/motion/state /data/bench/settings /dev/video0 /tmp/motion/picture /tmp/motion/sound 2>> /tmp/gst.log | (
	STREAM_STATE=/tmp/state/stream STREAM_KEYFRAME=/tmp/state/keyframe STREAM_CLIPS=/data/bench/clips STREAM_MOTION=/tmp/motion/state STREAM_SETTINGS=/data/bench/settings /bench/rtspserve 8554 /data/bench/rtsp.conf 9999 /bench/speak $HOLD 2>> /tmp/rtsp.log
	# rtspserve is no longer root and cannot end the pipeline: do it here
	sleep 1
	kill 0
)
# straight on when the pipeline was ended for privacy; otherwise a pause, so
# that a pipeline that cannot start does not spin
[ "$(cat /data/bench/settings/privacy 2> /dev/null)" = 1 ] || sleep 5
