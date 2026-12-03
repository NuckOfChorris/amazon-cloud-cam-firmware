# Network interfaces of the firmware

This page describes what a converted camera offers on the network, as implemented in firmware release 1.8 (control service API level 13):

- the **control service**, a small HTTP service on TCP port 8555 (`native/speakd.c`);
- the **announcement** by multicast DNS (`native/mdnsd.c`);
- the **RTSP stream** on TCP port 8554 (`native/rtspserve.c`);
- the **update file** and how an update travels (`tools/update_sign.py`, `tools/update_send.py`, `native/otad.c`);
- **motion** and **Wi-Fi networks**, both part of the control service.

Names like `bench20` are build numbers of the firmware image. They carry no other meaning.

The Home Assistant integration that uses all of this is in a separate repository, [amazon-cloud-cam-integration](https://github.com/NuckOfChorris/amazon-cloud-cam-integration).

## Contents

- [Common rules](#common-rules)
- [Control service](#control-service)
- [Claiming: giving the camera its login](#claiming-giving-the-camera-its-login)
- [Settings kept on the camera](#settings-kept-on-the-camera)
- [Sound against picture](#sound-against-picture)
- [The second stream](#the-second-stream)
- [Sounds](#sounds)
- [Looking after itself](#looking-after-itself)
- [Maintenance access](#maintenance-access)
- [Set-up mode](#set-up-mode)
- [Announcement by multicast DNS](#announcement-by-multicast-dns)
- [RTSP stream](#rtsp-stream)
- [Firmware updates over the network](#firmware-updates-over-the-network)

## Common rules

These hold for the control service and for the stream.

| Rule | Detail |
|---|---|
| One login | The camera has one user name and password. The stream and the control service share it |
| Digest login | HTTP Digest, realm `cloudcam`. The password is never sent |
| What the camera stores | One line, `<user>:<32 hexadecimal digits>`, in `/data/bench/rtsp.conf`. The digits are MD5 of `user:cloudcam:password`. The password itself is stored nowhere |
| No login stored | Nobody is served. The camera is "unclaimed" and waits to be given a login (see [claiming](#claiming-giving-the-camera-its-login)) |
| Local clients only | A client is served only if its address lies in the subnet of the interface its connection arrived on. No address is written into the firmware. A client behind a router is refused |
| Not root | Each service opens its port and reads the login file as root, then becomes an unprivileged account (user ID 9999) before it reads a byte from a client |
| Plain traffic | There is no TLS. The login is protected by Digest. Picture, sound and commands travel in the clear on the local network |
| Login read once | The services read the login file at their start. After a change they have to be restarted (`/bench/restart.sh` does it) |

## Control service

HTTP/1.x on TCP port 8555. One request per connection.

### Limits

| Limit | Value |
|---|---|
| Request headers | 4 kB at most, all within 10 s |
| Body of `/play` and of the settings | 8 MB at most |
| Body of `POST /update` | 12 MiB plus 4096 bytes at most |
| Body of `POST /claim` | 1024 bytes at most |
| Nonce lifetime | 300 s. A nonce from an earlier answer can be used for a later request within that time |
| Login scope | The `uri` in the Digest login must be the path that is asked for. A login made for one path is not accepted for another |
| `Expect: 100-continue` | Honoured. The service answers `100 Continue` only when the login is good |

### Login

Every request needs the Digest login, except `GET /claim` and `POST /claim`.

A request without a good login gets `401 Unauthorized` with a `WWW-Authenticate: Digest realm="cloudcam", nonce="...", qop="auth"` header and the body `{"error": "log in"}`.

### API levels

`GET /info` reports the level as `api`.

| Level | First image | Adds |
|---|---|---|
| 1 | `bench14` | `/info` |
| 2 | `bench15` | `viewers` and `status_light` in `/status`; `/status-light`; `/identify` |
| 3 | `bench19` | `/update` |
| 4 | `bench20` | `ir_fixed` and `ir_level` in `/status`; `/ir-fixed`; `/ir-level` |
| 5 | `bench21` | `/wifi` |
| 6 | `bench21` | `/motion`; `/motion-sensitivity`; `motion` and `motion_sensitivity` in `/status` |
| 7 | `bench23` | `/flip`, `/mirror`, `/bitrate`, `/key-frame-distance`, `/frame-rate`; `/privacy`; `/light`, `/light-colour`; `/health`; `/time`; `night`, `light_level` and `motion_level` in `/status` |
| 8 | `bench24` | `/motion-zones`; `/snapshot` |
| 9 | `bench25` | `/record`, `/record-space`, `/clips` |
| 10 | `bench26` | `/ssh`, `/watchdog`; the five `/sound-...` settings, `sound_...` in `/status`, `sounds` in `/motion`; `ssh_button`, `button_pressed` in `/status`; more in `/health` |
| 12 | `bench28` | `/sound-advance`; `sound_advance` in `/status` |
| 13 | 1.0 | `version` in `/info`; a `version=` line in an update file's manifest; the SSH server is off unless its setting says on |
| 11 | `bench27` | The second stream: `/second-stream`, `/second-size`, `/second-frame-rate`, `/second-bitrate`; `second_...` in `/status`; `rtsp_second_path` in `/info` |

The level is defined in one place, `native/api-level.h`, which the control service and the announcement both use.

`/claim` came with `bench16` and did not change the level.

### Requests

`POST` is accepted wherever `PUT` is listed. Settings answer with the stored value as plain text and a line end. A value out of range gets `400` and changes nothing.

| Request | Body | Answer (status 200 unless noted) | Effect |
|---|---|---|---|
| `GET /info` | | `{"id": "<twelve digits>", "name": "cloudcam-<last six>", "model": "PB04JL", "firmware": "bench100", "version": "1.0", "rtsp_port": 8554, "rtsp_second_path": "/sub", "api": 13}` | Which unit this is. `version` is the release number, for people; `firmware` is the name of the image, which is what an update file names and what the updater compares (see [release numbers](#release-numbers)). Firmware from before 1.0 has an empty `version`. `rtsp_second_path`: where the stream server offers the second, small stream when it is switched on. `id` is the unit's hardware address as twelve hexadecimal digits |
| `GET /status` | | `{"playing": false, "speaker_volume": 60, "mic_volume": 10, "night_vision": "auto", "viewers": 0, "status_light": true, "ir_fixed": false, "ir_level": 50, "motion": false, "motion_sensitivity": 66, "motion_level": 0, "motion_zones": "", "motion_zones_max": 4, "night": false, "light_level": 57, "flip": false, "mirror": false, "bitrate": 3146, "key_frame_distance": 30, "frame_rate": 30, "privacy": false, "light": false, "light_colour": "ffffff", "record": false, "record_space": 200, "ssh": true, "ssh_button": false, "button_pressed": false, "watchdog": true, "sound_baby_cry": false, "sound_dog_bark": false, "sound_glass_break": false, "sound_smoke_alarm": false, "sound_anomaly": false, "second_stream": false, "second_size": "640x360", "second_frame_rate": 5, "second_bitrate": 300, "sound_advance": 90}` | `ssh_button`: maintenance access is on for an hour because the button was pressed three times. `button_pressed`: the button was pressed in the last five minutes. `viewers`: how many clients are playing the stream. `motion`: see `/motion`; `null` while the detector is not running. `night`: whether the picture is in night vision now (`null` without a pipeline). `light_level`: the light sensor in lux (`null` without a reading). With privacy on, `motion`, `night` and `light_level` are `null` |
| `POST /play` | A WAV file: 16-bit samples, one or two channels, any rate | `{"playing": true, "bytes": <n>}` | Plays it through the speaker. `409` while a sound is playing. `415` if the body is not a WAV file |
| `POST /play?volume=40` | The same | The same | Plays at this volume (0 to 100) for this one sound |
| `POST /stop` | | `{"playing": false}` | Stops what is playing |
| `GET /speaker-volume` | | `60` | |
| `PUT /speaker-volume` | `0` to `100` | The number | Used from the next sound on. 100 is the amplifier chip's 0 dB; each point less is 0.4 dB less; 0 is silence. Default 60 |
| `GET /mic-volume` | | `10` | |
| `PUT /mic-volume` | `0` to `12` | The number | 3 dB a step. Set on the video chip at once. Default 10 |
| `GET /night-vision` | | `auto`, `day` or `night` | The choice, not the present state |
| `PUT /night-vision` | `auto`, `day` or `night` | The word | Followed within a second, without restarting the stream |
| `GET /ir-fixed` | | `on` or `off` | |
| `PUT /ir-fixed` | `on` or `off` | The word | Off (default): the infrared LEDs are as bright as the night vision logic makes them. On: they are held at `/ir-level` whenever it is night |
| `GET /ir-level` | | `50` | |
| `PUT /ir-level` | `0` to `100` | The number | Per cent; 0 is off. Used while `/ir-fixed` is on. Followed within a second |
| `GET /motion` | | `{"motion": true, "count": 7, "level": 40, "sensitivity": 66, "sounds": {"smoke_alarm": {"heard": false, "count": 0}}}` | A small answer meant for asking every second or two. `sounds`: for each kind of sound that is listened for, whether it is heard (held for ten seconds after its end) and how often it has begun since the stream started; `null` while the sound detector is not running. See [sounds](#sounds). `motion`: something moves in the picture; held for ten seconds after the last movement; `null` while the detector is not running. `count`: how often motion has started since the stream did. `level`: 0 to about 250, the highest of the last two seconds. See [motion](#motion) |
| `GET /motion-sensitivity` | | `66` | |
| `PUT /motion-sensitivity` | `0` to `100` | The number | 0 switches detection off, 33 is low, 66 medium, 100 high. Default 66. Followed within a second |
| `GET /motion-zones` | | `0,0,100,20;60,50,40,50` | Areas of the picture in which motion is ignored: up to four rectangles, each `left,top,width,height` in per cent of the picture, separated by `;`. Empty: none |
| `PUT /motion-zones` | The same; an empty body takes them all away | The zones in the one agreed form | Followed within a second |
| `GET /flip`, `GET /mirror` | | `on` or `off` | |
| `PUT /flip`, `PUT /mirror` | `on` or `off` | The word | The picture upside down, left to right. Both together turn it half round |
| `GET /bitrate` | | `3146` | |
| `PUT /bitrate` | `200` to `8000` | The number | The encoder's target in kbit/s |
| `GET /key-frame-distance` | | `30` | |
| `PUT /key-frame-distance` | `5` to `300` | The number | Frames between two key frames |
| `GET /frame-rate` | | `30` | |
| `PUT /frame-rate` | `1` to `30` | The number | The encoder's frames a second. Night vision lowers the sensor's rate in the dark by itself, whatever this says |
| `GET /privacy` | | `on` or `off` | |
| `PUT /privacy` | `on` or `off` | The word | On: the stream's pipeline is ended and not started again, so nothing reads the picture or the microphone; the stream's port is closed; the light is steady red. The speaker and this service go on working. See [privacy](#privacy) |
| `GET /light` | | `on` or `off` | |
| `PUT /light` | `on` or `off` | The word | The front light as a lamp, in the colour below |
| `GET /light-colour` | | `ffffff` | |
| `PUT /light-colour` | Six hexadecimal digits: red, green, blue | The digits | The brightness is in them: `400000` is a dim red |
| `GET /snapshot` | | The stream's latest key frame: a small H.264 file, `video/h264` | A still picture without opening the stream. See [still picture](#still-picture). `503` while there is no picture, `409` with privacy on |
| `GET /health` | | `{"uptime": 86400, "time": 1796000000, "temperature": 57.0, "memory_free": 41000, "tmp_used": 3, "clock_settable": true, "slot": "a", "stream_starts": 1, "network": "up", "picture": "up", "storage": "up", "storage_written": 5123, "storage_life_used": null, "storage_free": 459000, "storage_size": 499000, "wifi_restarts": 0, "service_restarts": 0, "logs_trimmed": 0, "restarts_in_a_row": 0, "watchdog_last": "nothing"}` | Seconds running; the camera's clock in seconds since 1970; degrees Celsius on the board; kB of memory free or only cache; per cent of the RAM disk in use; the image slot that is running; how often the stream's pipeline was started since the camera was; and what the camera's own watchdog has seen and done (see [looking after itself](#looking-after-itself)): `network` is `up`, `down` or `unused` (no Wi-Fi network stored), `picture` is `up`, `down` or `private`. `null` where the watchdog says nothing |
| `PUT /time` | Seconds since 1970 | `{"time": <n>}` | Sets the camera's clock, which starts in the past after every restart. `503` if the service may not set it |
| `GET /record` | | `on` or `off` | |
| `PUT /record` | `on` or `off` | The word | On: movement is also written to clips on the camera. See [clips](#clips-of-motion) |
| `GET /record-space` | | `200` | |
| `PUT /record-space` | `20` to `400` | The number | Megabytes the clips may take; the oldest are deleted to make room |
| `GET /clips` | | `{"clips": [{"name": "1796000000-360-12000", "bytes": 1500000}], "used": 1500000, "space": 200, "record": true}` | The clips on the camera |
| `GET /clips/<name>` | | The clip, `video/h264` | `404` for a name that is not a clip's |
| `DELETE /clips/<name>` | | `{"deleted": true}` | |
| `GET /sound-advance` | | `90` | |
| `PUT /sound-advance` | `0` to `500` | The number | Milliseconds by which the stream's sound is marked earlier than the video chip marks it. Followed within a second. See [sound against picture](#sound-against-picture) |
| `GET /second-stream` | | `on` or `off` | |
| `PUT /second-stream` | `on` or `off` | The word | On: the video chip encodes the picture a second time, small, and the stream server offers it at the path `/sub`. Switching it on or off restarts the stream. See [the second stream](#the-second-stream) |
| `GET /second-size` | | `640x360` or `1280x720` | |
| `PUT /second-size` | One of the two | The size | Followed within a second, while it runs |
| `GET /second-frame-rate` | | `5` | |
| `PUT /second-frame-rate` | `1` to `15` | The number | Frames a second. A key frame comes every two seconds |
| `GET /second-bitrate` | | `300` | |
| `PUT /second-bitrate` | `100` to `2000` | The number | kbit/s |
| `GET /sound-baby-cry`, `/sound-dog-bark`, `/sound-glass-break`, `/sound-smoke-alarm`, `/sound-anomaly` | | `on` or `off` | |
| `PUT` each of them | `on` or `off` | The word | Whether the sound detector listens for this kind. Every change restarts the stream. See [sounds](#sounds) |
| `GET /ssh` | | `on` or `off` | |
| `PUT /ssh` | `on` or `off` | The word | Maintenance access: whether the SSH server runs. Off ends it and its open sessions within a few seconds. See [maintenance access](#maintenance-access) |
| `GET /watchdog` | | `on` or `off` | |
| `PUT /watchdog` | `on` or `off` | The word | Whether the camera restarts what stays away. See [looking after itself](#looking-after-itself) |
| `GET /wifi` | | See [Wi-Fi networks](#wi-fi-networks) | The stored networks' names and how Wi-Fi is |
| `POST /wifi` | A sealed request | `202` and `{"wifi": "received"}` | Stores or removes a network. See [Wi-Fi networks](#wi-fi-networks) |
| `GET /status-light` | | `on` or `off` | |
| `PUT /status-light` | `on` or `off` | The word | Off: the front light stays dark while the stream is in use. A fault still flashes |
| `POST /identify` | | `{"identify": true}` | The front light flashes white for ten seconds |
| `GET /update` | | See [updates](#firmware-updates-over-the-network) | How far an update is |
| `POST /update` | A signed update file | `202` and `{"update": "received", "bytes": <n>}` | Hands the file to the updater. See [updates](#firmware-updates-over-the-network) |
| `GET /claim`, `POST /claim` | | See [claiming](#claiming-giving-the-camera-its-login) | No login needed |
| Anything else | | `404` and `{"error": "no such thing here"}` | |

Error answers are JSON of the form `{"error": "<text>"}`.

| Status | When |
|---|---|
| `400` | Malformed request, a body that stopped short, or a value out of range |
| `401` | No login, a wrong login, a stale nonce, or a login made for another path |
| `404` | Unknown path |
| `409` | `/play` while a sound is playing; `/update` while an update is being installed, or with privacy on; `/snapshot` with privacy on; `/claim` on a camera that has a login |
| `413` | Body larger than the limit |
| `415` | `/play` with something that is not a WAV file |
| `500` | The camera could not store or start something |
| `503` | `/update` while the updater is not running; `/wifi` in an image without the Wi-Fi helper |
| `507` | `/update`: the file could not be stored |

`POST /update` with a body smaller than 1 MiB gets `400`: no image is that small.

### Examples

With curl, on the camera's own network. `<camera>` is the camera's address or `cloudcam-<last six>.local`.

```
curl --digest -u <user>:<password> http://<camera>:8555/status
curl --digest -u <user>:<password> -X PUT --data night http://<camera>:8555/night-vision
curl --digest -u <user>:<password> --data-binary @chime.wav http://<camera>:8555/play
```

`tools/announce.py` is a test client for all of these. It reads the login from a two-line credentials file and never prints the password.

### Notes

- `playing` goes back to `false` by itself when the sound ends. The service plays one sound at a time.
- `night_vision` in `/status` is the choice. Whether the camera is in its night state right now is not reported.
- A successful login also tells the camera that it can be reached. The firmware uses that when it decides whether a newly installed image works (see [updates](#firmware-updates-over-the-network)).
- The default speaker volume of 60 comes from one listening test with the speaker hand-held on its contacts: 70 sounded a little distorted, 50 a little quiet.

## Claiming: giving the camera its login

A camera with no login stored is **unclaimed**. It takes a new login over the network, encrypted, for five minutes after a press of its button. Nobody has to type a password.

### The button

| Action | Effect |
|---|---|
| Held for 2 s | The front light starts flashing white: keep holding |
| Held for 10 s | **Reset.** The login and the settings (speaker volume, microphone volume, night vision, status light, infrared settings) are forgotten, and from release 1.5 the stored Wi-Fi networks too. The camera is unclaimed and open to a claim for five minutes; one without a cable restarts in set-up mode |
| Pressed briefly, camera unclaimed | Open to a claim for five minutes from now |
| Pressed briefly, any camera | For five minutes the updater accepts a signed image older than the one running, which it refuses otherwise |
| Pressed briefly three times within 3 s | Maintenance access (the SSH server) runs for one hour, whatever its setting says. The light flashes white for three seconds |
| Pressed briefly five times within 5 s | **Set-up mode** (release 1.4 on): the camera restarts as a Wi-Fi network of its own. The login and the settings stay. The light flashes white for three seconds |

A reset does not touch the firmware, the SSH key, the SSH host key, or the two internal echo canceller switches. Up to release 1.4 it kept the stored Wi-Fi networks as well.

### `GET /claim`

No login. Answer:

```
{"unclaimed": true, "window": false, "key": "<64 hexadecimal digits>"}
```

| Field | Meaning |
|---|---|
| `unclaimed` | The camera has no login |
| `window` | The button was pressed in the last five minutes, so a claim is accepted now |
| `key` | The camera's public key for the claim. Empty when the camera is claimed. The key pair is made new at every start of the service |

### `POST /claim`

No login. The body is three lines of hexadecimal:

1. the sender's public key (32 bytes);
2. a nonce (24 bytes);
3. the text `<user name>` + line feed + `<password>`, encrypted to the camera's key with NaCl `crypto_box` (X25519, XSalsa20, Poly1305).

| Rule | Value |
|---|---|
| User name | 1 to 32 characters of `a-z`, `0-9`, `-` and `_` |
| Password | 8 to 128 printable ASCII characters |

| Answer | When |
|---|---|
| `200` and `{"claimed": true}` | Accepted and handed on |
| `400` | Not three lines of hexadecimal, could not be decrypted, or a name or password outside the rules |
| `403` | The window is closed: press the button first |
| `409` | The camera already has a login |
| `413` | Body over 1024 bytes |
| `429` | Ten failed attempts since the service started. It refuses until its next start |

After a `200` the login is installed within about two seconds, and the stream and the control service restart with it. A client should then log in with the new login to confirm.

### How it is kept safe

- The control service runs unprivileged and cannot install a login. It computes the stored hash and hands `user:hash` to a second program, `keyd` (`native/keyd.c`), which runs as root.
- `keyd` installs the login only if the camera is unclaimed, its own five-minute window is open, the request is a plain file owned by the control service's account, and its one line has exactly the allowed form. Anything else is deleted unread.
- The encryption keeps the new login from somebody who only listens on the network. It does **not** protect against somebody who can alter traffic on the network during those five minutes. The button press is what limits that.
- TweetNaCl does the cryptography on the camera. The Home Assistant integration uses PyNaCl.

`tools/stream_password.py` is the other way to set a login: over SSH, for somebody who holds the camera's SSH key. `keyd` notices a login put there or removed by that route.

## Settings kept on the camera

Files in `/data/bench/settings`, owned by the control service's account. They outlast a restart. An update writes only a boot slot, so it does not touch them.

| File | Values | Default | Set through |
|---|---|---|---|
| `speaker-volume` | 0 to 100 | 60 | `/speaker-volume` |
| `mic-volume` | 0 to 12 | 10 | `/mic-volume` |
| `night-vision` | 0 automatic, 1 day, 2 night | 0 | `/night-vision` |
| `status-light` | 1 or 0 | 1 | `/status-light` |
| `ir-fixed` | 1 or 0 | 0 | `/ir-fixed` |
| `ir-level` | 0 to 100 | 50 | `/ir-level` |
| `motion-sensitivity` | 0 to 100 | 66 | `/motion-sensitivity` |
| `motion-zones` | Up to four of `left,top,width,height` in per cent, separated by `;` | None | `/motion-zones` |
| `flip`, `mirror` | 1 or 0 | 0 | `/flip`, `/mirror` |
| `bitrate` | 200 to 8000 (kbit/s) | 3146 | `/bitrate` |
| `key-frame-distance` | 5 to 300 (frames) | 30 | `/key-frame-distance` |
| `frame-rate` | 1 to 30 | 30 | `/frame-rate` |
| `privacy` | 1 or 0 | 0 | `/privacy` |
| `light`, `light-colour` | 1 or 0; a colour as one number (red x 65536 + green x 256 + blue) | 0; white | `/light`, `/light-colour` |
| `record` | 1 or 0 | 0 | `/record` |
| `record-space` | 20 to 400 (MB) | 200 | `/record-space` |
| `sound-advance` | 0 to 500 (ms) | 90 | `/sound-advance` |
| `second-stream` | 1 or 0 | 0 | `/second-stream` |
| `second-size` | 360 or 720 (lines) | 360 | `/second-size` |
| `second-frame-rate` | 1 to 15 | 5 | `/second-frame-rate` |
| `second-bitrate` | 100 to 2000 (kbit/s) | 300 | `/second-bitrate` |
| `sound-baby-cry`, `sound-dog-bark`, `sound-glass-break`, `sound-smoke-alarm`, `sound-anomaly` | 1 or 0 | 0 | `/sound-...` |
| `ssh` | 1 or 0 | 0 from release 1.0 on (a constant in `native/ssh-init.sh`; it was 1 before) | `/ssh` |
| `watchdog` | 1 or 0 | 1 | `/watchdog` |
| `echo-cancel` | 0 switches echo cancelling off at the next restart | On | The file only |
| `hold-back` | 1 keeps the talker's hold-back on even with echo cancelling | Off | The file only |

## Motion

Amazon's own motion detector is on the camera's system partition (the GStreamer element `motiondetect` with `libmotiondetect.so` and `/system/etc/motiondetect_config.json`). The firmware runs it; it did not have to be written.

- The video chip has a second output, `/dev/video1`. On it the chip sends, for every frame, its encoder's analysis of the picture: 146,056 bytes in the same qbox framing as the video, stream type 2839. The detector judges by a map of one byte per macroblock (120 x 68 of them, 16 pixels each) at the start of that data. No picture is decoded, and the detector costs the camera a few per cent of its processor.
- For every frame the detector puts out a 232-byte record (`MOTN`, 58 little-endian words). Word 9 is 1 while it says there is motion, word 49 is its running level (0 to about 250), word 13 the sensitivity, word 53 "scene unstable" (the first 60 frames), word 55 "exposure stable".
- `gstrun` reads those records, holds motion for ten seconds after the detector's last, and writes a small state file every two seconds (`/tmp/motion/state`, in a directory of root's, because `gstrun` is root); the control service answers `/motion` from it. A file that has grown old means the detector is not running, and `motion` is `null`.
- Motion is held off for five seconds after night vision changes between day and night, and after that until the detector has said "still" once.

How the fields were found is in [writeup.md](writeup.md#motion).

**Zones.** The detector's property `zones` takes rectangles in which it is to see nothing: `[x, y, width, height]` in pixels of the 1920 x 1080 picture, fifteen at most. (Found by replaying recorded frames with movement written into them, `tools/motion_replay.py --zones`: a zone over the movement takes the count to nothing, a zone elsewhere changes nothing.) The control service keeps up to four as per cent of the picture (`/motion-zones`), and `gstrun` hands them to the detector at the start and whenever they change. Movement over about a fifth of the picture or more is not counted as motion at all: the detector takes it for a change of light.

## Still picture

`rtspserve` keeps the stream's latest key frame, with its parameter sets in front, in `/tmp/state/keyframe` (written every two seconds at most). `GET /snapshot` hands that file out: 50 to 150 kB of H.264 that any decoder turns into one picture.

```
ffmpeg -f h264 -i snapshot.h264 -frames:v 1 still.jpg
```

The camera does not make the JPEG itself: its processor has no time for that, and the video chip's JPEG encoder is not in Amazon's configuration of the chip. The picture is at most a few seconds old. A client that only wants stills need not hold the stream open.

## Privacy

With `privacy` on, `gstrun` switches the infrared LEDs off and ends the pipeline, and the stream script starts no other while the setting holds. Nothing on the camera reads the picture or the microphone then, and port 8554 is closed. The front light is steady red. `/status` reports `null` for motion, night and the light level; `/snapshot` answers `409`; an update is refused with `409`, because a new image is only kept once the camera has been seen to work with it, picture included. Switching it off brings the picture back in about eight seconds. The setting outlasts a restart.

## Clips of motion

With `record` on, `rtspserve` writes the stream's frames to a file in `/data/bench/clips` while the motion state says "motion": from the key frame before the movement (the frames since the last key frame are kept in memory for that) until the motion state ends, which is ten seconds after the last movement. A clip is two minutes long at most; longer movement goes on in the next file, from a key frame.

- A clip is plain H.264 with start codes: the stream's own data, nothing encoded again, no sound. A file cut off by a power failure is good up to there.
- Its name is `<seconds since 1970 at its start>-<frames>-<milliseconds long>`. Frames and length together give the frame rate, which the data does not carry.
- `ffmpeg -r <frames a second> -f h264 -i clip.h264 -c copy clip.mp4` makes a file every player takes.
- The clips take `record-space` megabytes at most; the oldest are deleted before a new one is begun.
- `GET /clips/<name>` is sent by a child process, so the control service stays free for other requests during a download.

A clip that is being written when the stream restarts is lost.

A client that polls every two seconds sees every movement, because of the ten-second hold. `count` is there for clients that ask less often.

## Sound against picture

Two things were found by measuring (the infrared filter's click, which the microphone hears, against the frame in which the picture's brightness jumps; `tools/rtsp_check.py --times` records when each frame and each sound packet was taken):

- The video chip marks sound about a tenth of a second late against the picture: the click was 129 to 144 ms after the picture's change. The stream server moves the sound's time stamps earlier by `sound-advance` milliseconds (90 by default); with that the click is 28 to 44 ms after the change, about what the filter needs to travel.
- A frame arrives about 0.3 s after the sound of the same moment, because the encoder takes that long. A player that goes by the time stamps does not mind; one that plays what arrives would. The stream server holds each sound packet until a frame of its moment has been sent (600 ms at the longest), so the two arrive together. The picture is not delayed.

## The second stream

The video chip can encode the picture twice. With `second-stream` on, the stream server offers a small copy beside the 1080p stream, for software that recognises objects or for a dashboard:

| | |
|---|---|
| Address | `rtsp://<user>:<password>@<camera>:8554/sub`. `404` while it is switched off |
| Picture | H.264 Main, 640 x 360 or 1280 x 720, 1 to 15 frames a second, a key frame every two seconds |
| Sound | The same Opus track as the main stream |
| Cost | Measured: the main stream at 29.2 frames a second without it, 28.4 with 640 x 360 at 5, 27.8 with 1280 x 720 at 10 |
| Not served from it | The still picture, the clips and the state file are the main stream's |

How it is done, and how it was found, is in [writeup.md](writeup.md#the-second-stream). In short: Amazon's configuration of the chip asks for one encoder. At every start of the pipeline `gstrun` makes a copy of that file with a scaler and a second encoder added and hands it to Amazon's library in its place; when the pipeline plays it tunes and starts the chip's second multiplexed channel with V4L2 controls. The stream server tells the two pictures apart by the stream id in each box's header.

## Sounds

Amazon's sound detector is on the camera's system partition (the GStreamer element `audiodetect`, Audio Analytic's library, models in `/system/etc/audioanalytic`). The firmware runs it when asked.

- Five kinds: baby cry, dog bark, glass break, smoke alarm, and "anomaly" (something unusual for the room). Each has a setting; all are off to begin with, and the detector is then not in the pipeline.
- What is heard is in `GET /motion` as `sounds`, held for ten seconds after the sound's end, with a count.
- **Every change of one of the five settings restarts the stream.** The detector starts its sensors anew whenever it is told which to listen for, and doing that while it is at work crashed the pipeline in two tries of three. So it is told once, before the pipeline starts.
- It listens to the microphone's plain sound from the chip's first sound device, beside the Opus stream from the second, as Amazon's firmware did.
- Cost: the pipeline takes 11 % of the processor without it, 17 % with two kinds, 27 % with all five.
- Tested with a made-up smoke alarm fed in from a file, and with the "anomaly" kind through the microphone. **Not tested with real sounds in a room.** It does not hear what the camera's own speaker plays.

## Looking after itself

`watchd` (root) restarts what stays away, so that a camera without a cable does not need a person:

| What stays away | First | Then |
|---|---|---|
| A network address (only when a Wi-Fi network is stored) | 5 minutes: Wi-Fi is started again | 15 minutes: the camera is restarted |
| An answer from the control service (`GET /info` on the loopback, once a minute) | 10 minutes: the service is started again | 20 minutes: the camera is restarted |
| The picture, with privacy off | | 15 minutes: the camera is restarted |
| The storage (release 1.6 on): a block read from the eMMC itself once a minute, by a child process; a read that fails or is not back in 20 seconds counts | | 5 minutes: the camera is restarted, by the kernel's own call, with no program loaded and nothing written |

- Each restart in a row doubles the "restarted" times (15, 30, 60, 120 minutes, then 4 hours for good); ten quiet minutes set that back. The count is kept in `/data/bench/watchd-count`.
- The storage restart has no growing patience: the count cannot be written when the storage is gone. `GET /health` says `storage` (`up`, `down`) from release 1.6 on, in firmware of the same API level. From 1.7 it also has `storage_written`, the kB written to the eMMC since the start, and `storage_life_used`, the per cent of its life that the chip itself says are used: `null` when the chip gives no estimate, which only eMMC of version 5.0 and later do (the test unit's is 4.5). From 1.8 it has `storage_free` and `storage_size`: the kB that our programs can still fill and the kB in all on the partition that holds the settings and the clips (about 500 MB on these cameras), `null` when the partition cannot be asked. The numbers are the kernel's own, kept in memory, so asking for them reads nothing from the chip.
- The setting `watchdog` switches the restarting off.
- Every log in RAM that passes 256 kB is cut back to its newest 128 kB, once a minute, whatever the setting says.
- `benchguard`, a shell script that needs none of our programs: seven minutes after the start, a slot that is still on trial means a restart. So an update in which our programs do not run at all still comes back by itself.
- **Tested** with stand-ins (`tools/pi-tests/pi_watchd_test.py`) and, since release 1.3, on a network: with the Wi-Fi link cut on purpose the camera started Wi-Fi again after 300 s and was back on the network at 354 s. An address on a Wi-Fi interface counts as "on a network" only while the interface is joined; before 1.3 a lost access point went unnoticed, because the address stays.

## Maintenance access

The SSH server (key login only, root) runs while the setting `ssh` is not 0, or for one hour after three brief presses of the button. When neither holds, the server and its open sessions are ended. The image's default is "on", a constant in `native/ssh-init.sh`; a camera that leaves the bench should have it off, because the key gives complete control of every camera it is on.

## Wi-Fi networks

The camera keeps up to four Wi-Fi entries and joins whichever network is in range; the one stored last is preferred. The rules exist so that a camera without a cable cannot be cut off by a mistake:

- Adding never removes or replaces anything. A name that is already stored, sent with another key (a changed password, or a typing mistake), becomes a second entry beside the first; `wpa_supplicant` tries both. Only the very same name and key again just moves that entry to the front.
- Removing a name takes away one entry of it: one the camera is not connected through, if there is a choice.
- The entry the camera is connected through, and the last entry of all, are not removed unless the camera has another way in (an address on an interface that is not Wi-Fi).
- A fifth entry is refused.

### `GET /wifi`

```
{"state": "completed", "current": 0, "address": "192.0.2.7", "signal": -58,
 "networks": ["686f6d65"], "max": 4, "country": "NZ", "seq": 1, "result": "stored",
 "key": "<64 hex>"}
```

| Field | Meaning |
|---|---|
| `state` | `off` while Wi-Fi is not running, otherwise what `wpa_supplicant` says: `scanning`, `associating`, `completed` (connected), ... |
| `current` | Which stored network the camera is connected to (an index into `networks`), or `null` |
| `address`, `signal` | The address on the Wi-Fi interface, and the received strength in dBm (`null` when not connected) |
| `networks` | The stored names in hexadecimal, preferred first. A name stored with two keys appears twice. Keys are never shown |
| `max` | How many networks can be stored |
| `seq`, `result` | How many requests have been handled since the start, and what became of the last: `stored`, `removed`, or the reason it was refused. `seq` also goes into the next request (below) |
| `key` | The camera's public key for `POST /wifi` (X25519, made at every start) |

### `POST /wifi`

The body is three lines of hexadecimal, exactly as for a claim: the sender's public key (32 bytes), a nonce (24 bytes), and the request sealed to the camera's key (NaCl `crypto_box`). The request, before sealing, is one of:

```
add
<seq, as GET /wifi just gave it>
<network name, hexadecimal>
<WPA2 key, 64 hexadecimal digits>
<country code, two capital letters>        (optional)
```

```
remove
<seq, as GET /wifi just gave it>
<network name, hexadecimal>
```

- The WPA2 key is PBKDF2-HMAC-SHA1 of the password with the network name as salt, 4096 rounds, 32 bytes: what WPA2 itself derives. The sender works it out. **The password never reaches the camera.**
- The request is sealed because HTTP Digest protects the login, not the body, and a network's key is worth protecting from anybody listening.
- The `seq` line ties a request to the list as the sender saw it. A request made for an earlier state, or one caught on the network and sent again, gets `409`. So does a second request while an earlier one is still waiting.
- `202` means the request was handed to the Wi-Fi helper (`native/wifid.c`, root). Ask `GET /wifi` until `seq` changes and read `result`. The helper answers first and touches the link two seconds later, so that a client that came in over Wi-Fi can read the answer; such a client should still expect the camera to be out of reach for a moment afterwards.
- Storing the first network starts Wi-Fi; removing the last one (possible only with a cable) stops it.
- WPA2 with a pre-shared key only.
- On the camera the files are in `/data/bench/wifi`, a directory of root's: `networks` (the helper's own list), `wpa.conf` (made from it, read by `wpa_supplicant` through its group), and `sockets` (the one place that belongs to the Wi-Fi user).

**State of testing:** tested with stand-ins for the radio (62 checks) and, since 1 December 2026, on the air: the test camera joined a WPA2 network stored from Home Assistant and has run on Wi-Fi alone since. One network and one router so far. See [writeup.md](writeup.md#what-is-not-done-not-tested-or-known-to-be-weak).

## Set-up mode

From release 1.4, and only in an image that holds the access point driver (see the write-up). A start in which the camera does not join a network but is one.

| | |
|---|---|
| When | No network is stored; or the button was pressed five times; or a network given in set-up mode could not be joined within three minutes (it is then forgotten again). A camera with an address on its cable and no stored network stays as it is |
| The network | Named like the camera (`cloudcam-<last six>`), no password, channel 1. The camera is 192.168.4.1 and gives out addresses; every name asked for is answered with its own address |
| `GET /` on port 80 | The page (`native/setup-page/index.html`), and `/nacl.js` beside it. Any other path or host is answered with a redirect to the page, which is what makes a phone open it |
| `GET /state` | `{"name": "cloudcam-<last six>", "key": "<64 hex>", "seq": 0, "result": "", "stored": 0, "max": 4, "reason": "none", "networks": [{"ssid": "<hex>", "signal": 86, "usable": true}]}`. `key` is the public key for the request below; `reason` is `none`, `asked` (the button) or `failed` (the last network given could not be joined); `networks` is what the radio heard before a phone joined, strongest first; `usable` says whether it is a kind the camera can join (WPA or WPA2 with a password) |
| `POST /wifi` | A new network, sealed exactly as for the control service's `POST /wifi`: three lines of hexadecimal (the sender's public key, a nonce, the box) around `add`, the `seq` from `/state`, the name in hexadecimal and the 64-digit WPA2 key, one to a line. 202: stored by the camera a moment later; ask `/state` until `seq` changes. No login: a camera in set-up mode has none that the person in front of it knows, and adding a network is all that can be done here |
| After a network is given | The camera restarts and joins it. If it cannot within three minutes, the network is forgotten and the camera is back in set-up mode with `reason` = `failed` |
| How it ends otherwise | With networks stored, after ten minutes (twenty once a phone has joined) the camera restarts normally. With none it stays |
| The light | Blue and green, slow pulse, as for an unclaimed camera |

The stream and the control service are not the point of this mode; the camera is on no network but its own.

## Announcement by multicast DNS

`mdnsd` lets the network find the camera without anybody knowing its address. It answers multicast DNS (RFC 6762) and announces one service (DNS-SD, RFC 6763). No login is involved.

### Records

`<name>` is `cloudcam-` followed by the last six hexadecimal digits of the unit's hardware address.

| Name | Type | Content | Lifetime |
|---|---|---|---|
| `<name>.local` | A | The camera's address on that network | 120 s |
| `_cloudcam._tcp.local` | PTR | `<name>._cloudcam._tcp.local` | 4500 s |
| `<name>._cloudcam._tcp.local` | SRV | Port 8555, host `<name>.local` | 120 s |
| `<name>._cloudcam._tcp.local` | TXT | See below | 4500 s |
| `_services._dns-sd._udp.local` | PTR | `_cloudcam._tcp.local` | 4500 s |

Answers sent straight back to an ordinary resolver carry a lifetime of 10 s.

### TXT entries

| Entry | Value |
|---|---|
| `id` | The unit's hardware address, twelve hexadecimal digits. The same value as `id` in `/info` |
| `model` | `PB04JL` |
| `fw` | The firmware image's name, for example `bench20` |
| `rtsp` | The stream's port, 8554 |
| `api` | The control service's API level, the same number as `api` in `/info`. (Images before `bench21` announced `2` here whatever their real level: a bug.) |
| `claimed` | `1`, or `0` while the camera has no login and waits to be given one |

Nothing in the announcement is secret. The name and the ID come from the unit's hardware address, which every device on the network sees anyway.

### Behaviour

| Point | What it does |
|---|---|
| Interfaces | Every 3 s it looks at the network interfaces. It uses each one that is up, has a link, and has an IPv4 address that is not link-local |
| Announcing | Three times, a second apart, when an address appears or changes, and again when `claimed` changes |
| Answering | To the multicast group, or straight back to an asker whose source port is not 5353. At most ten answers a second |
| Goodbye | On a clean stop it sends its records with a lifetime of 0 |
| Packet size | It reads packets of up to 9000 bytes with any number of questions. Home Assistant asks for about 200 service types in one packet |
| Not done | No probing for a name conflict, no IPv6 answers, no known-answer suppression |

`tools/mdns_find.py` finds cameras from a PC.

## RTSP stream

```
rtsp://<user>:<password>@<camera>:8554/
```

Tested with ffmpeg, ffprobe, and Home Assistant (Generic Camera and the project's own integration). go2rtc, VLC and Frigate speak the same protocol. They were not tested as separate clients.

### Protocol

| Point | How |
|---|---|
| Version | RTSP 1.0 |
| Methods | `OPTIONS`, `DESCRIBE`, `SETUP`, `PLAY`, `TEARDOWN`, `GET_PARAMETER`. `SET_PARAMETER` is answered with 200 and ignored. `OPTIONS` needs no login |
| Login | Digest, realm `cloudcam`. Six failed attempts close the connection |
| Transport | RTP inside the RTSP connection only (TCP, "interleaved"). A `SETUP` that asks for UDP gets `461 Unsupported Transport`; ffmpeg then asks again for TCP by itself. One connection, no extra ports |
| Session | `timeout=60` |
| Clients | Up to six at once |
| Before the first picture | `DESCRIBE` gets `503` with `Retry-After: 2` until the video chip has delivered its parameter sets |
| Idle connections | A connection that is not playing is closed after 30 s |

### Tracks

| Track | Control | Payload type | Content |
|---|---|---|---|
| Video | `track1` | 96, `H264/90000` | H.264 Main profile, 1920x1080, up to 30 frames/s. `packetization-mode=1`. Parameter sets are in the description |
| Sound | `track2` | 97, `opus/48000/2` | The video chip's own Opus stream: 16 kHz mono, three 20 ms frames per packet. Offered only while audio is arriving |
| Talk-back | `track3` | 8 and 0, `PCMA/8000` and `PCMU/8000`, `a=sendonly` | Sound the client sends to the camera's speaker. Offered only when asked for |

- Time stamps are the video chip's own. The chip's 90 kHz stamp goes into the video RTP header. The sound's stamp is scaled to the 48 kHz clock that the Opus RTP rules ask for.
- Every five seconds the server sends an RTCP sender report per track, tying both to one wall clock. Players use that to keep sound and picture in step.
- A client may set up the video alone. Sound starts for a client once its picture has started.
- A new player gets nothing until the next key frame (every 30 frames, so one a second at the full rate), then SPS, PPS and that frame.
- A client that cannot take a frame within two seconds is dropped. The chip is never held up.
- If the chip sends nothing for 15 s the server exits and the start-up script restarts the whole pipeline. A restart takes a few seconds.
- In a dark room without night vision the chip lowers its frame rate to about 9 to 13 frames/s. That is the chip's exposure control, not the server.

### Talking back

This is the ONVIF "backchannel" over RTSP.

1. The client sends `Require: www.onvif.org/ver20/backchannel` in its `DESCRIBE`. Only then is `track3` in the description.
2. The client does `SETUP` for `track3`, then `PLAY`.
3. The client sends RTP packets with G.711 A-law or mu-law, 8 kHz, on that track's channel. The camera plays them.

| Rule | Detail |
|---|---|
| One talker | One at a time. Packets from anybody else are ignored while one is talking |
| End of talk | Two seconds without a packet, or the client leaving |
| Echo | With the echo canceller running (the default), the talker hears the camera's side while talking, with his own voice reduced |
| Hold-back | When the echo canceller is not running, the talker is not sent the microphone's sound while he talks and for half a second after. Everybody else hears everything |

`tools/rtsp_check.py` is the test client for the stream, the sound and talk-back.

### Stream state for other programs

The server writes `clients=<n>` and `video=<0|1>` to `/tmp/state/stream` at every change and every two seconds. The front light, the control service (`viewers`) and the update check read it. A file older than six seconds counts as "the stream program is not running".

## Firmware updates over the network

A new firmware image can be installed without a cable. The login alone installs nothing: the update must also be **signed** with the owner's update key.

### The update file (`.ccupdate`)

| Bytes | Content |
|---|---|
| 0 to 15 | The text `CLOUDCAM-UPDATE1` |
| 16 to 79 | Ed25519 signature of the 256 bytes that follow |
| 80 to 335 | The manifest: text lines, padded with zero bytes |
| 336 onward | The boot image, exactly as `tools/make_bootimg.py` wrote it |

Manifest lines:

```
name=<the image's name, as in its header>
size=<bytes of the image>
sha512=<of the image, hexadecimal>
version=<the release number; from 1.0 on>
```

The camera goes by `name`. `version` is there for whoever offers the file to its owner: the Home Assistant integration shows it.

**Release notes behind the image** (from release 1.7's tools on). After the image a file may have the line `CLOUDCAM-NOTES1` between two line feeds and then the release's notes as text (UTF-8, 16 kB at most). `update_sign.py sign` takes them from the part of `CHANGELOG.md` headed with the release's number. They are for people: the integration shows them before an update. They are not signed and not for the camera. Whoever sends the file to a camera sends the header and the `size` bytes of the image and stops there; `update_send.py` and the integration both do, and the camera's updater takes a file of exactly that length.

### Release numbers

From 1.0 on a release has a number, set in one place: `VERSION` in `tools/make_bootimg.py`. Two things carry it: the file `/bench/release` in the image (the control service says it as `version`) and the manifest's `version` line (`tools/update_sign.py` reads it out of the image).

The image also keeps a name of the old kind, derived from the number: 1.0 is `bench100`, 1.12 is `bench112`, 2.0 is `bench200`. It is not shown to anybody, but two things depend on it. The bootloader starts only an image whose name begins with `bench`. And the updater refuses an image whose number is lower than the running one's unless the camera's button was pressed, so the names have to count upwards; `bench100` follows `bench28`, the last image without a release number.

### Keys

| Key | Where |
|---|---|
| Private update key | Made once with `tools/update_sign.py keygen`. Kept outside the repository. Never printed. Without it there are no more updates over the network |
| Public update key | Compiled into the updater (`native/update-key.h`, written by `tools/update_sign.py header`) |

The update key is separate from the bootloader's signing key.

### Making and sending one

```
python tools/update_sign.py sign <private key file> <boot image> <output.ccupdate>
python tools/update_send.py <credentials file> <camera> send <output.ccupdate> --follow
```

`update_sign.py sign` refuses any image that the camera's bootloader would not start. It applies the bootloader's checks: Android boot header, a name starting with `bench`, 4 kB pages, the expected kernel address, no second stage, 1 to 12 MiB, exactly as long as the header says, the SHA-1 of kernel and ramdisk as in the header, and a kernel command line that does not name the NOR chip's partitions.

### The flow, for a client

1. `GET /update` with the login. Remember `seq`.
2. `POST /update` with the update file as the body, with the login already in the request, so that the file travels once. The nonce from step 1 is good for five minutes. `202` means received, not installed.
3. `GET /update` until `seq` has changed. Only then does `state` speak of this file. `refused` or `failed`: it is over, and `detail` says why. `restarting`: the camera goes away.
4. When the camera answers again, `last_result` is `trial`, then `installed` (and `GET /info` shows the new firmware), or `not-running` if the camera went back to the image before.

Asking is itself part of the trial: the camera confirms a new image only once a login has been accepted by it.

### `GET /update`

```
{"state": "idle", "detail": "", "name": "", "seq": 0,
 "last_name": "bench19", "last_slot": "b", "last_result": "installed"}
```

| Field | Meaning |
|---|---|
| `state` | `idle`, `checking`, `writing`, `restarting`, `refused` or `failed` |
| `detail` | Why, for `refused` and `failed` |
| `name` | The update in hand |
| `seq` | How many update files the updater has taken up since it started |
| `last_name`, `last_slot` | The last update that was installed, and the slot it went to |
| `last_result` | `trial` (started, not yet confirmed), `installed`, or `not-running` (the camera went back to the image before it) |

### What the camera does with an update file

The control service only stores the file in RAM (`/tmp/update`) for the updater. It never looks into it. The updater, `otad`, runs as root and does the following, stopping at the first thing that is not right:

| Step | What |
|---|---|
| 1 | Takes the file only if it is a plain file owned by the control service's account and of a sane size. Reads all of it into its own memory and deletes the file |
| 2 | Checks the Ed25519 signature over the manifest. Then checks that the image is as long as the manifest says and has its SHA-512 |
| 3 | Checks that the image is one the bootloader will start (the same list as the signing tool, without the SHA-1, which the bootloader checks at every start) |
| 3a | Compares the number in the image's name (`bench27`: 27; the name is inside what is signed) with that of the running image. An older one is refused unless the button was pressed in the last five minutes. The same number is accepted |
| 4 | Asks which slot is running. Refuses unless that slot is marked successful |
| 5 | Marks the other slot as holding nothing startable ("parked") |
| 6 | Writes the image to the other slot's partition, has the kernel drop its cached copy, reads the partition back and compares every byte |
| 7 | Marks the other slot as preferred and on trial for three starts. Notes what was installed |
| 8 | Restarts the camera, and takes up nothing more |

After the restart the bootloader starts the new image on trial. The image is confirmed when the camera has worked for twenty seconds: picture arriving from the video chip, a network address, and a login accepted by the control service since this start. If that does not happen within 300 s the camera restarts, which costs the trial one of its three starts. When they are used up, the bootloader goes back to the image that was running before.

The updater opens `boot_a` or `boot_b` and nothing else. The running slot, the bootloader slots, the NOR chip and every other partition are out of its reach by construction.

### Measured

| Event | Time |
|---|---|
| Sending 10 MB on a local network | 1 s |
| Checking | 7 s |
| Writing the slot and reading it back | 5 s |
| New image installed and confirmed | 84 to 85 s after sending |
| An update that fails its trial on purpose: camera back on the old image, untouched | About 17 minutes after sending |

### Refusals seen in testing

| Sent | Result |
|---|---|
| An update with a wrong login | `401` before anything is stored |
| An update signed with another key | `refused (the signature is not the owner's)` |
| An update with one bit of the image changed | `refused (the image does not have its manifest's SHA-512)` |

### Known limits

- An image with a lower number than the running one is refused unless the camera's button was pressed in the last five minutes. Nothing else orders images.
- The Home Assistant integration has the client side: an update file is uploaded in the integration's options and installed from a Firmware update entity. `tools/update_send.py` remains the reference implementation and the command-line route.
- A new image in which Linux starts but none of our programs do is restarted by a shell script after seven minutes, and one in which nothing takes over the hardware watchdog is reset after one minute (bootloader build 10). Either way the trial loses a start, and after the last one the old image is back. An update that falls back for this reason was not run as one sequence. See [writeup.md](writeup.md#the-two-slot-bootloader).
