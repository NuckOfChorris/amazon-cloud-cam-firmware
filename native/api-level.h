/*
 * The level of the control service's interface: what speakd says in /info
 * ("api") and mdnsd announces (TXT "api"). One place, so that the two cannot
 * drift apart again (until bench21 mdnsd went on announcing 2). The levels
 * are listed in the header of speakd.c.
 */
#define CONTROL_API 12
#define CONTROL_API_TEXT "12"
