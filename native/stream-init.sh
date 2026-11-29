#!/system/bin/sh
# Started by init from our own ramdisk (service "benchstream" in
# init.mt7628.rc, see tools/make_bootimg.py --stream). Starts the video chip
# and serves its H.264 on TCP port 8554. When the pipeline ends this script
# ends, and init starts it again.
#
# Everything it writes goes to /tmp, which is RAM: nothing on the eMMC.
export HOME=/tmp
export GST_REGISTRY=/tmp/gst-registry.bin
rm -f $GST_REGISTRY
cd /tmp
PIPE="gc6500v4l2src device=/dev/video0 name=VideoSrc buffers=9 sensor-framerate=30 change-isp-framerate=true keyframe-max-dist=30 ! video/x-qbox,width=1920,height=1080,framerate=30/1 ! fdsink fd=1"
/bench/gstrun 0 "$PIPE" 2> /tmp/gst.log | /bench/h264serve 8554 2> /tmp/serve.log
sleep 5
