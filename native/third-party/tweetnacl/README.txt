TweetNaCl, version 20140427, by Daniel J. Bernstein, Bernard van Gastel, Wesley
Janssen, Tanja Lange, Peter Schwabe and Sjaak Smetsers. Public domain.
Fetched unchanged from https://tweetnacl.cr.yp.to/20140427/tweetnacl.c and
tweetnacl.h on 29 Nov 2026.

sha256 tweetnacl.c 02e65bc3013ff2168983365e55906bc783c4c7e0a60d8100f17bb303a17175c4
sha256 tweetnacl.h 43f29ad721d9927b747b0100ab4160c119e7bb180c7c98a66e4bf79d31244287

Used by native/speakd.c for the encrypted claim (crypto_box: X25519, XSalsa20,
Poly1305). speakd supplies randombytes() from /dev/urandom. Checked against
PyNaCl 1.6.2 (libsodium), the library Home Assistant ships, by
tools/pi-tests/claim_test.py.
