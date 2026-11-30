#!/usr/bin/env python3
"""Test client for native/rtspserve.c: log in, play for a while, check the
stream, save it as plain H.264.

    python rtsp_check.py <host> [--port 8554] [--user cam] [--password-file f]
                         [--seconds 10] [--out file.h264] [--negative]
                         [--audio-out file.opus] [--no-audio] [--talk file.wav]
                         [--path sub] [--times file.json]

The password comes from --password-file (first line) or the environment
variable RTSP_PASSWORD; it is never printed. With --negative it also checks
that the server refuses what it should: no login, a wrong password, UDP.

Prints: the server's answers in short, frames and key frames received, the
frame rate by the stream's own time stamps and by the clock, and whether any
packet was missing or out of order. When the camera offers sound (Opus) it
is set up too: packets, their spacing, and how far sound and picture are
apart by the server's own sender reports. --no-audio leaves the sound out.
--audio-out saves the sound as an Ogg Opus file (browsers and ffmpeg play it).
--talk sends a WAV file (8 kHz, one channel, 16 bit) to the camera's speaker
while playing: it asks for the talk-back track the ONVIF way, sets it up, and
sends the sound as G.711 A-law, one 20 ms packet at a time.
"""
import base64
import hashlib
import os
import re
import socket
import sys
import time

argv = sys.argv[1:]


def opt(name, default):
    if name in argv:
        i = argv.index(name)
        v = argv[i + 1]
        del argv[i:i + 2]
        return v
    return default


port = int(opt("--port", "8554"))
user = opt("--user", "cam")
# --times file.json: for every frame and every sound packet, its time on the camera's clock
# (from its RTP time stamp and the server's sender reports), for measuring sound against picture
times_out = opt("--times", None)
# --path sub: the second, small picture (rtsp://<camera>:8554/sub)
path = opt("--path", "").strip("/")
if path:
    path += "/"
pw_file = opt("--password-file", None)
seconds = float(opt("--seconds", "10"))
out_path = opt("--out", None)
audio_out = opt("--audio-out", None)
talk_path = opt("--talk", None)
negative = "--negative" in argv
if negative:
    argv.remove("--negative")
no_audio = "--no-audio" in argv
if no_audio:
    argv.remove("--no-audio")
host = argv[0]
password = open(pw_file).readline().rstrip("\r\n") if pw_file else os.environ.get("RTSP_PASSWORD", "")
URL = f"rtsp://{host}:{port}/{path}"


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()


def to_alaw(sample):
    """One 16-bit sample as G.711 A-law."""
    v = sample >> 3
    mask = 0xD5
    if v < 0:
        mask = 0x55
        v = -v - 1
    for seg, top in enumerate((0x1F, 0x3F, 0x7F, 0xFF, 0x1FF, 0x3FF, 0x7FF, 0xFFF)):
        if v <= top:
            return ((seg << 4) | ((v >> 1) & 0xF if seg < 2 else (v >> seg) & 0xF)) ^ mask
    return 0x7F ^ mask


talk_packets = []
if talk_path:
    import struct
    import wave
    w = wave.open(talk_path)
    if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (8000, 1, 2):
        sys.exit("--talk wants a WAV file with 8 kHz, one channel, 16 bit")
    pcm = struct.unpack(f"<{w.getnframes()}h", w.readframes(w.getnframes()))
    coded = bytes(to_alaw(x) for x in pcm)
    talk_packets = [coded[i:i + 160] for i in range(0, len(coded) - 159, 160)]

OGG_CRC = []
for _i in range(256):
    _r = _i << 24
    for _ in range(8):
        _r = ((_r << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if _r & 0x80000000 else (_r << 1) & 0xFFFFFFFF
    OGG_CRC.append(_r)


def ogg_page(serial, number, granule, packet, flags=0):
    """One Ogg page holding one whole packet."""
    lacing = bytes([255] * (len(packet) // 255) + [len(packet) % 255])
    head = (b"OggS\0" + bytes([flags]) + granule.to_bytes(8, "little") + serial.to_bytes(4, "little")
            + number.to_bytes(4, "little") + b"\0\0\0\0" + bytes([len(lacing)]) + lacing)
    crc = 0
    for byte in head + packet:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ OGG_CRC[(crc >> 24) ^ byte]
    return head[:22] + crc.to_bytes(4, "little") + head[26:] + packet


def ogg_opus(packets, samples_per_packet=2880):
    """Opus packets (mono) as an Ogg Opus file; 48 kHz sample positions."""
    out = bytearray()
    out += ogg_page(1, 0, 0, b"OpusHead" + bytes([1, 1]) + (0).to_bytes(2, "little")
                    + (16000).to_bytes(4, "little") + (0).to_bytes(2, "little") + b"\0", flags=2)
    out += ogg_page(1, 1, 0, b"OpusTags" + (10).to_bytes(4, "little") + b"rtsp_check" + (0).to_bytes(4, "little"))
    for i, pkt in enumerate(packets):
        out += ogg_page(1, 2 + i, (i + 1) * samples_per_packet, pkt, flags=4 if i == len(packets) - 1 else 0)
    return bytes(out)


class Rtsp:
    def __init__(self):
        self.s = socket.create_connection((host, port), timeout=10)
        self.buf = b""
        self.cseq = 0
        self.nonce = self.realm = None

    def fill(self):
        d = self.s.recv(65536)
        if not d:
            raise EOFError("the server closed the connection")
        self.buf += d

    def request(self, method, url, headers=(), pw=None, name=None):
        self.cseq += 1
        lines = [f"{method} {url} RTSP/1.0", f"CSeq: {self.cseq}", "User-Agent: rtsp_check"]
        if pw is not None and self.nonce:
            ha1 = md5(f"{name or user}:{self.realm}:{pw}")
            resp = md5(f"{ha1}:{self.nonce}:" + md5(f"{method}:{url}"))
            lines.append(f'Authorization: Digest username="{name or user}", realm="{self.realm}", '
                         f'nonce="{self.nonce}", uri="{url}", response="{resp}"')
        lines += list(headers)
        self.s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        return self.response()

    def response(self):
        """Next RTSP response; interleaved packets met on the way are kept."""
        while True:
            while self.buf[:1] == b"$":
                if not self.take_packet():
                    self.fill()
            if b"\r\n\r\n" in self.buf and not self.buf.startswith(b"$"):
                head, rest = self.buf.split(b"\r\n\r\n", 1)
                text = head.decode("latin-1")
                m = re.search(r"(?im)^Content-Length:\s*(\d+)", text)
                n = int(m.group(1)) if m else 0
                while len(rest) < n:
                    self.fill()
                    head, rest = self.buf.split(b"\r\n\r\n", 1)
                self.buf = rest[n:]
                status = int(text.split()[1])
                m = re.search(r'(?im)^WWW-Authenticate:\s*Digest realm="([^"]*)",\s*nonce="([^"]*)"', text)
                if m:
                    self.realm, self.nonce = m.group(1), m.group(2)
                return status, text, rest[:n].decode("latin-1")
            self.fill()

    packets = []

    def take_packet(self):
        if len(self.buf) < 4:
            return False
        n = int.from_bytes(self.buf[2:4], "big")
        if len(self.buf) < 4 + n:
            return False
        self.packets.append((self.buf[1], self.buf[4:4 + n]))
        self.buf = self.buf[4 + n:]
        return True


def expect(what, got, want):
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'}  {what}: {got}" + ("" if ok else f" (wanted {want})"))
    return ok


all_ok = True
if negative:
    print("Refusals:")
    r = Rtsp()
    all_ok &= expect("OPTIONS without login", r.request("OPTIONS", URL)[0], 200)
    all_ok &= expect("DESCRIBE without login", r.request("DESCRIBE", URL)[0], 401)
    all_ok &= expect("SETUP without login", r.request("SETUP", URL + "track1", ["Transport: RTP/AVP/TCP;unicast;interleaved=0-1"])[0], 401)
    all_ok &= expect("PLAY without login", r.request("PLAY", URL)[0], 401)
    all_ok &= expect("DESCRIBE with a wrong password", r.request("DESCRIBE", URL, pw=password + "x")[0], 401)
    all_ok &= expect("DESCRIBE with a wrong user name", r.request("DESCRIBE", URL, pw=password, name=user + "x")[0], 401)
    r.s.close()
    r = Rtsp()
    r.request("DESCRIBE", URL)
    closed = False
    try:
        for _ in range(8):
            r.request("DESCRIBE", URL, pw="wrong")
    except (EOFError, ConnectionError, socket.timeout):
        closed = True
    all_ok &= expect("connection closed after repeated wrong passwords", closed, True)
    r = Rtsp()
    r.request("DESCRIBE", URL)
    all_ok &= expect("SETUP asking for UDP", r.request("SETUP", URL + "track1", ["Transport: RTP/AVP;unicast;client_port=50000-50001"], pw=password)[0], 461)
    all_ok &= expect("PLAY before SETUP", r.request("PLAY", URL, pw=password)[0], 455)
    r.s.close()

print("Session:")
r = Rtsp()
all_ok &= expect("OPTIONS", r.request("OPTIONS", URL)[0], 200)
all_ok &= expect("DESCRIBE, first try", r.request("DESCRIBE", URL)[0], 401)
status, head, sdp = r.request("DESCRIBE", URL, ["Require: www.onvif.org/ver20/backchannel"] if talk_path else [],
                               pw=password)
all_ok &= expect("DESCRIBE with the password", status, 200)
if status != 200:
    sys.exit("RESULT: FAIL (no login)")
m = re.search(r"sprop-parameter-sets=([A-Za-z0-9+/=]+),([A-Za-z0-9+/=]+)", sdp)
plid = re.search(r"profile-level-id=([0-9a-fA-F]{6})", sdp)
sps, pps = (base64.b64decode(m.group(1)), base64.b64decode(m.group(2))) if m else (b"", b"")
print(f"  SDP: H264/90000 {'yes' if 'H264/90000' in sdp else 'NO'}, profile-level-id {plid.group(1) if plid else None}, "
      f"SPS {len(sps)} bytes, PPS {len(pps)} bytes")
status, head, _ = r.request("SETUP", URL + "track1", ["Transport: RTP/AVP/TCP;unicast;interleaved=2-3"], pw=password)
all_ok &= expect("SETUP (interleaved 2-3)", status, 200)
all_ok &= expect("server agrees to channels 2-3", "interleaved=2-3" in head, True)
m = re.search(r"(?im)^Session:\s*([^;\r\n]+)", head)
session = m.group(1) if m else ""
has_audio = "opus/48000" in sdp and not no_audio
print(f"  sound offered by the camera: {'yes (Opus)' if 'opus/48000' in sdp else 'no'}")
if has_audio:
    status, head, _ = r.request("SETUP", URL + "track2", ["Transport: RTP/AVP/TCP;unicast;interleaved=4-5",
                                                          f"Session: {session}"], pw=password)
    all_ok &= expect("SETUP of the sound track (interleaved 4-5)", status, 200)
if talk_path:
    all_ok &= expect("talk-back track offered (track3, sendonly)", "track3" in sdp and "a=sendonly" in sdp, True)
    status, head, _ = r.request("SETUP", URL + "track3", ["Transport: RTP/AVP/TCP;unicast;interleaved=6-7",
                                                          f"Session: {session}"], pw=password)
    all_ok &= expect("SETUP of the talk-back track (interleaved 6-7)", status, 200)
all_ok &= expect("PLAY", r.request("PLAY", URL, [f"Session: {session}"], pw=password)[0], 200)

t0 = time.time()
first = None
h264 = bytearray()
frames = keys = lost = count = 0
last_seq = None
first_ts = last_ts = None
fu = None
a_count = a_lost = a_bytes = 0
a_packets = []
a_last_seq = a_first_ts = a_last_ts = None
a_steps = {}
reports = {}                    # channel -> (ntp seconds, rtp time stamp)
v_stamps, a_stamps = [], []     # --times: the RTP time stamp of every frame and of every sound packet
keepalive_at = t0 + 4
r.s.settimeout(5)
talk_sent = 0
talk_t0 = time.time() + 1.0             # start talking one second into the stream
while time.time() - t0 < seconds:
    while talk_sent < len(talk_packets) and time.time() >= talk_t0 + talk_sent * 0.02:
        rtp = (bytes([0x80, 8]) + (talk_sent & 0xFFFF).to_bytes(2, "big") + ((talk_sent * 160) & 0xFFFFFFFF).to_bytes(4, "big")
               + b"\x12\x34\x56\x78" + talk_packets[talk_sent])
        r.s.sendall(b"$" + bytes([6]) + len(rtp).to_bytes(2, "big") + rtp)
        talk_sent += 1
    if not r.take_packet():
        r.fill()
        continue
    while r.packets:
        ch, p = r.packets.pop(0)
        if ch in (3, 5) and len(p) >= 28 and p[1] == 200:      # sender report
            ntp = int.from_bytes(p[8:12], "big") + int.from_bytes(p[12:16], "big") / 2 ** 32
            reports[ch - 1] = (ntp, int.from_bytes(p[16:20], "big"))
            continue
        if ch == 4 and len(p) > 12 and p[0] >> 6 == 2:
            a_count += 1
            a_bytes += len(p) - 12
            if audio_out:
                a_packets.append(bytes(p[12:]))
            aseq = int.from_bytes(p[2:4], "big")
            ats = int.from_bytes(p[4:8], "big")
            if a_last_seq is not None and aseq != (a_last_seq + 1) & 0xFFFF:
                a_lost += 1
            if a_last_ts is not None:
                step = (ats - a_last_ts) & 0xFFFFFFFF
                a_steps[step] = a_steps.get(step, 0) + 1
            a_last_seq, a_last_ts = aseq, ats
            a_stamps.append(ats)
            if a_first_ts is None:
                a_first_ts = ats
            continue
        if ch != 2 or len(p) < 13 or p[0] >> 6 != 2:
            continue
        count += 1
        if first is None:
            first = time.time()
        seq = int.from_bytes(p[2:4], "big")
        ts = int.from_bytes(p[4:8], "big")
        if last_seq is not None and seq != (last_seq + 1) & 0xFFFF:
            lost += 1
        last_seq = seq
        if first_ts is None:
            first_ts = ts
        last_ts = ts
        nal = p[12:]
        t = nal[0] & 0x1F
        if t == 28:
            if nal[1] & 0x80:
                fu = bytearray([(nal[0] & 0xE0) | (nal[1] & 0x1F)])
            if fu is not None:
                fu += nal[2:]
                if nal[1] & 0x40:
                    if fu[0] & 0x1F == 5:
                        keys += 1
                    h264 += b"\0\0\0\1" + fu
                    fu = None
        elif 1 <= t <= 23:
            if t == 5:
                keys += 1
            h264 += b"\0\0\0\1" + nal
        if p[1] & 0x80:
            frames += 1
            v_stamps.append(ts)
    if time.time() > keepalive_at:      # a request in the middle of the stream
        keepalive_at += 1e9
        all_ok &= expect("GET_PARAMETER while playing", r.request("GET_PARAMETER", URL, [f"Session: {session}"], pw=password)[0], 200)
elapsed = time.time() - (first or t0)
try:
    r.request("TEARDOWN", URL, [f"Session: {session}"], pw=password)
except (EOFError, ConnectionError, socket.timeout):
    pass
r.s.close()

span = ((last_ts - first_ts) & 0xFFFFFFFF) / 90000 if first_ts is not None else 0
print(f"Stream: {count} packets, {frames} frames ({keys} key frames), {len(h264)} bytes of H.264 in {elapsed:.1f} s")
if frames > 1 and span > 0:
    print(f"  frame rate by the stream's time stamps: {(frames - 1) / span:.2f}; by the clock: {frames / elapsed:.2f}")
all_ok &= expect("packets missing or out of order", lost, 0)
if talk_path:
    print(f"Talk-back: {talk_sent} of {len(talk_packets)} packets sent ({talk_sent * 0.02:.1f} s of sound)")
    all_ok &= expect("talk-back packets sent", talk_sent > 0, True)
if has_audio:
    a_span = ((a_last_ts - a_first_ts) & 0xFFFFFFFF) / 48000 if a_first_ts is not None else 0
    print(f"Sound: {a_count} packets, {a_bytes} bytes, {a_span:.1f} s by its time stamps"
          + (f", {a_bytes * 8 / a_span / 1000:.1f} kbit/s" if a_span else "")
          + f"; steps between packets (48 kHz units): {dict(sorted(a_steps.items()))}")
    if talk_path:
        # held back while talking: one gap in the numbering is how that shows
        all_ok &= expect("gaps in the sound packets (one, where the microphone was held back)", a_lost <= 1, True)
    else:
        all_ok &= expect("sound packets missing or out of order", a_lost, 0)
    if audio_out and a_packets:
        open(audio_out, "wb").write(ogg_opus(a_packets))
        print(f"  saved {audio_out}")
    if talk_path:
        # the server holds the microphone back from whoever is talking (he would hear himself)
        held = max(0.0, elapsed - a_count * 0.06)
        print(f"  microphone sound held back from this talker for about {held:.1f} s of the {elapsed:.1f} s")
        all_ok &= expect("some microphone sound before or after talking", a_count > 5, True)
    else:
        all_ok &= expect("sound packets received", a_count > seconds * 5, True)
    all_ok &= expect("sender reports for both tracks", sorted(reports), [2, 4])
    if 2 in reports and 4 in reports and last_ts is not None and a_last_ts is not None:
        v_time = reports[2][0] + (((last_ts - reports[2][1] + 2 ** 31) & 0xFFFFFFFF) - 2 ** 31) / 90000
        a_time = reports[4][0] + (((a_last_ts - reports[4][1] + 2 ** 31) & 0xFFFFFFFF) - 2 ** 31) / 48000
        if times_out:
            import json

            def on_clock(report, stamp, rate):
                return report[0] + (((stamp - report[1] + 2 ** 31) & 0xFFFFFFFF) - 2 ** 31) / rate
            json.dump({"video": [on_clock(reports[2], x, 90000) for x in v_stamps],
                       "audio": [on_clock(reports[4], x, 48000) for x in a_stamps]}, open(times_out, "w"))
            print(f"  saved {times_out}: when each frame and each sound packet was taken, by the camera's clock")
        print(f"  last picture and last sound packet are {abs(v_time - a_time) * 1000:.0f} ms apart on the camera's clock"
              f" (the {'sound' if a_time > v_time else 'picture'} is the newer)")
        all_ok &= expect("sound and picture within 0.3 s of each other", abs(v_time - a_time) < 0.3, True)
all_ok &= expect("frames received", frames > seconds * 5, True)
all_ok &= expect("at least one key frame", keys > 0, True)
if out_path:
    open(out_path, "wb").write(h264)
    print(f"  saved {out_path}")
print("RESULT:", "PASS" if all_ok else "FAIL")
sys.exit(0 if all_ok else 1)
