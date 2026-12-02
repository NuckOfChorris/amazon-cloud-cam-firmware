TweetNaCl.js 1.0.3, by Dmitry Chestnykh and Devi Mandiri. Public domain
(the Unlicense; see LICENSE). nacl.min.js fetched unchanged from
https://unpkg.com/tweetnacl@1.0.3/nacl.min.js on 1 Dec 2026.

sha256 nacl.min.js 973cc5733cc7432e30ee4682098f413094f494bccf76a567c23908c5035ddbbc

Used by the set-up page (native/setup-page/index.html, served by
native/setupd.c as /nacl.js) to seal the new network's name and key to the
camera (nacl.box: X25519, XSalsa20, Poly1305), the same box the control
service opens with the C TweetNaCl beside this directory.
