/* Headless storage probe entry. Explicit pre-provisioned 0700 app directory in argv[1]. */
.intel_syntax noprefix
.text
.globl _start
_start:
 cmp qword ptr [rsp], 2
 jne native_fault
 mov rsi, [rsp+16]
 mov rdi, -100
 mov edx, 0xb0000
 xor r10d, r10d
 mov eax, 257
 syscall
 test rax, rax
 js native_fault
 mov [rip+file_root], rax
 sub rsp, 144
 mov rdi, rax
 mov rsi, rsp
 mov eax, 5
 syscall
 test rax, rax
 jne native_fault
 test dword ptr [rsp+24], 077 /* private: no group/other access */
 jne native_fault
 mov eax, 107 /* geteuid */
 syscall
 cmp eax, [rsp+28]
 jne native_fault
 add rsp, 144
 call axiom_init
 xor eax, eax
 call native_get
 mov r12, rax /* fixture exit status via slot 0 */
 mov rdi, [rip+file_root]
 mov eax, 3
 syscall
 mov rdi, r12
 mov eax, 60
 syscall
.globl native_fault
native_fault:
 mov edi, 70
 mov eax, 60
 syscall
.globl native_frame
native_frame:
 xor eax, eax
 ret
.bss
.align 16
.globl state
state: .skip 4096
.globl buffer
buffer: .skip 8
.section .note.GNU-stack,"",@progbits
