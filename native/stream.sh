#!/system/bin/sh
# On the camera: start the video chip and serve its H.264 on TCP port 8554.
# Runs until the pipeline fails. Logs: gst.log, serve.log beside this script.
#   KEYDIST   frames between key frames (default 30: one a second)
#   EXTRA     more properties for the source element, e.g. "target-bitrate=2000000"
cd /data/local/tmp
# A registry of our own, rebuilt at every start: with the cached one left by a
# first run, the next run does not find the gc6500 elements.
export GST_REGISTRY=/data/local/tmp/gst-registry.bin
rm -f $GST_REGISTRY
PIPE="gc6500v4l2src device=/dev/video0 name=VideoSrc buffers=9 sensor-framerate=30 change-isp-framerate=true keyframe-max-dist=${KEYDIST:-30} $EXTRA ! video/x-qbox,width=1920,height=1080,framerate=30/1 ! fdsink fd=1"
./gstrun 0 "$PIPE" 2> gst.log | ./h264serve 8554 2> serve.log
