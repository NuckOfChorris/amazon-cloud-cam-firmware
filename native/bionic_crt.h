/*
 * Start-up code for a program linked against the camera's own C library
 * (bionic, Android 5.1, MIPS o32) with a generic GNU cross toolchain.
 * Include once, after main() is declared. After bionic's crtbegin.
 */
#ifndef BIONIC_CRT_H
#define BIONIC_CRT_H

typedef struct {
	void (**preinit_array)(void);
	void (**init_array)(void);
	void (**fini_array)(void);
} structors_array_t;

void __libc_init(void *raw_args, void (*onexit)(void),
		 int (*slingshot)(int, char **, char **),
		 structors_array_t const *const structors) __attribute__((noreturn));

int main(int argc, char **argv, char **envp);

void _start_c(void *raw_args)
{
	static const structors_array_t none = { 0, 0, 0 };

	__libc_init(raw_args, 0, main, &none);
}

__asm__(
"	.text\n"
"	.align	4\n"
"	.globl	__start\n"
"	.globl	_start\n"
"	.type	__start,@function\n"
"	.ent	__start\n"
"__start:\n"
"_start:\n"
"	.frame	$sp,32,$ra\n"
"	.set	noreorder\n"
"	bal	1f\n"
"	nop\n"
"1:\n"
"	.cpload	$ra\n"
"	.set	reorder\n"
"	move	$a0, $sp\n"
"	addiu	$sp, $sp, -32\n"
"	.cprestore 16\n"
"	la	$t9, _start_c\n"
"	jalr	$t9\n"
"2:	b	2b\n"
"	.end	__start\n"
);

#endif
