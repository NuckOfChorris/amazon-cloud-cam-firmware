#!/bin/bash
# Runs on the Pi: the checked build of rtspserve fed from a recording with
# picture and sound, then the test client and ffprobe/ffmpeg on both tracks.
cd ~/cloud-cam/rtsptest || exit 1
pkill -f rtspserve-host 2>/dev/null
pkill -f qbox_feed.py 2>/dev/null
PW=only-for-this-test
printf '%s\n' "$PW" > test.pw
printf 'cam:%s\n' "$(printf 'cam:cloudcam:%s' "$PW" | md5sum | cut -d' ' -f1)" > test.conf
(python3 qbox_feed.py av.qbox --seconds 70 | /tmp/rtspserve-host 8554 test.conf 2> serve.log) &
sleep 3
echo "=== test client, picture and sound"
python3 rtsp_check.py 127.0.0.1 --password-file test.pw --seconds 12 --negative
echo "=== test client, picture only"
python3 rtsp_check.py 127.0.0.1 --password-file test.pw --seconds 4 --no-audio | tail -5
echo "=== ffprobe: both tracks"
timeout 25 ffprobe -v error -rtsp_transport tcp -show_entries stream=index,codec_name,codec_type,width,height,sample_rate,channels -of compact "rtsp://cam:$PW@127.0.0.1:8554/" 2>&1 | head -8
echo "=== ffmpeg: 8 s into a file, then decode it and measure the sound level"
timeout 40 ffmpeg -v error -rtsp_transport tcp -i "rtsp://cam:$PW@127.0.0.1:8554/" -t 8 -c copy -y av-rtsp.mkv 2>&1 | head -8
ffprobe -v error -show_entries stream=codec_name,duration,start_time,nb_frames:stream_tags=DURATION -of compact av-rtsp.mkv 2>&1 | head -6
timeout 90 ffmpeg -v info -i av-rtsp.mkv -af volumedetect -f null - 2>&1 | grep -E "mean_volume|max_volume|Error|error" | head -6
echo "decode exit: ${PIPESTATUS[0]}"
sleep 1
pkill -f qbox_feed.py; sleep 1; pkill -f rtspserve-host
echo "=== server log"
grep -E "ERROR|runtime error|Sanitizer|SUMMARY|stack smashing" serve.log | head -10
tail -2 serve.log
rm -f test.pw
