/*
 * EXAMPLE ONLY. The updater (otad.c) is built with native/update-key.h, the
 * PUBLIC half of YOUR update key, which you make yourself:
 *
 *     python tools/update_sign.py keygen <private key file, kept outside any repository>
 *     python tools/update_sign.py header <private key file> > native/update-key.h
 *
 * The file is 32 bytes as a C initialiser list, like the lines below. An
 * all-zero key, as here, is refused by the updater when it starts, so that
 * a build made with this example by mistake cannot be given an update.
 */
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
