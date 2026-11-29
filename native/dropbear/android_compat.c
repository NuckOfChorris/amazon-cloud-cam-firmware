/*
 * Linked into a static (glibc) Dropbear for the camera.
 *
 * Android has no /etc/passwd, /etc/group or /etc/shells, and a static glibc
 * program cannot load the name-service modules it would use to look users
 * up. These definitions come before libc on the link line and replace its
 * look-ups: there is exactly one account, root, whose home is in our ramdisk
 * and whose shell is Android's.
 */
#include <grp.h>
#include <pwd.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

static struct passwd root_pw = {
	.pw_name = "root",
	.pw_passwd = "x",
	.pw_uid = 0,
	.pw_gid = 0,
	.pw_gecos = "root",
	.pw_dir = "/bench/home",
	.pw_shell = "/system/bin/sh",
};

struct passwd *getpwnam(const char *name)
{
	return (name && strcmp(name, "root") == 0) ? &root_pw : NULL;
}

struct passwd *getpwuid(uid_t uid)
{
	return uid == 0 ? &root_pw : NULL;
}

struct group *getgrnam(const char *name)
{
	(void)name;
	return NULL;
}

/* Keep the groups init started the service with. */
int initgroups(const char *user, gid_t group)
{
	(void)user;
	(void)group;
	return 0;
}

/* Same object file as initgroups in libc, so it has to be replaced with it. */
int getgrouplist(const char *user, gid_t group, gid_t *groups, int *ngroups)
{
	(void)user;
	if (*ngroups < 1) {
		*ngroups = 1;
		return -1;
	}
	groups[0] = group;
	*ngroups = 1;
	return 1;
}

static int shell_index;

char *getusershell(void)
{
	return shell_index++ == 0 ? "/system/bin/sh" : NULL;
}

void setusershell(void)
{
	shell_index = 0;
}

void endusershell(void)
{
	shell_index = 0;
}
