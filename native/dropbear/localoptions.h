/*
 * Dropbear build options for the camera (copied into the source tree as
 * localoptions.h). Key login only, Ed25519 only, nothing forwarded.
 */
#define DROPBEAR_SVR_PASSWORD_AUTH 0
#define DROPBEAR_SVR_PAM_AUTH 0
#define DROPBEAR_CLI_PASSWORD_AUTH 0
#define DROPBEAR_SVR_PUBKEY_AUTH 1

#define DROPBEAR_RSA 0
#define DROPBEAR_DSS 0
#define DROPBEAR_ECDSA 0
#define DROPBEAR_ED25519 1
#define DROPBEAR_SK_KEYS 0

#define DROPBEAR_X11FWD 0
#define DROPBEAR_SVR_AGENTFWD 0
#define DROPBEAR_CLI_AGENTFWD 0
#define DROPBEAR_SVR_LOCALTCPFWD 0
#define DROPBEAR_SVR_REMOTETCPFWD 0
#define DROPBEAR_SVR_LOCALSTREAMFWD 0
#define DROPBEAR_CLI_LOCALTCPFWD 0
#define DROPBEAR_CLI_REMOTETCPFWD 0
#define DROPBEAR_SFTPSERVER 0
#define DO_MOTD 0

#define ED25519_PRIV_FILENAME "/data/bench/dropbear_ed25519_host_key"
#define DROPBEAR_PIDFILE "/tmp/dropbear.pid"
#define DEFAULT_PATH "/sbin:/bench:/system/bin:/system/xbin"
#define DEFAULT_ROOT_PATH "/sbin:/bench:/system/bin:/system/xbin"
