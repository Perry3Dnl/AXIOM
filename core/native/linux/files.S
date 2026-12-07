/* Direct Linux x86-64 device files. AXIOM ABI: rax, rcx, rdx; result rax.
 * Single-threaded milestone. All names are relative to a pinned directory fd.
 * No libc, paths from AXIOM, interpreter, current-directory changes or elevation.
 */
.intel_syntax noprefix
.text
.macro save
 push rbx
 push rbp
 push rsi
 push rdi
 push r12
 push r13
 push r14
 push r15
.endm
.macro restore
 pop r15
 pop r14
 pop r13
 pop r12
 pop rdi
 pop rsi
 pop rbp
 pop rbx
 ret
.endm
.macro number
 cmp rax, 999999999
 ja native_fault
.endm
.macro index
 cmp rcx, 1048575
 ja native_fault
.endm

/* rax number -> rsi canonical NUL-terminated name, scratch is private. */
file_name:
 lea rsi, [rip+file_name_end]
 mov byte ptr [rsi], 0
 sub rsi, 4
 mov dword ptr [rsi], 0x7778612e /* .axw */
 mov ecx, 10
1:
 xor edx, edx
 div rcx
 add dl, '0'
 dec rsi
 mov [rsi], dl
 test rax, rax
 jne 1b
 ret

/* r12 number, eax open flags -> rbx fd, rdx byte length; rax -1 on failure.
 * Preserves r12-r15, rbp. O_NOFOLLOW is x86-64 UAPI, not ARM64's value.
 */
file_open:
 mov r8d, eax
.Lopen_retry:
 mov rax, r12
 call file_name
 mov edi, [rip+file_root]
 mov edx, r8d
 or edx, 0xa0800 /* O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK */
 mov r10d, 0600
 mov eax, 257 /* openat */
 syscall
 cmp rax, -4 /* EINTR */
 je .Lopen_retry
 test rax, rax
 js 9f
 mov rbx, rax
 sub rsp, 144
 mov rdi, rbx
 mov rsi, rsp
 mov eax, 5 /* fstat */
 syscall
 test rax, rax
 jne 8f
 mov eax, [rsp+24]
 and eax, 0xf000
 cmp eax, 0x8000 /* regular */
 jne 8f
 cmp qword ptr [rsp+16], 1 /* refuse shared hard links */
 jne 8f
 mov rdx, [rsp+48]
 cmp rdx, 8388608
 ja 8f
 test dl, 7
 jne 8f
 add rsp, 144
 mov rax, rbx
 ret
8:
 add rsp, 144
 mov rdi, rbx
 mov eax, 3
 syscall
9:
 mov rax, -1
 ret

.globl device_file_size
device_file_size:
 number
 save
 mov r12, rax
 xor eax, eax
 call file_open
 test rax, rax
 js 1f
 shr rdx, 3
 mov r12, rdx
 mov rdi, rbx
 mov eax, 3
 syscall
 mov rax, r12
1:
 restore

.globl device_file_read
device_file_read:
 number
 index
 save
 mov r12, rax
 mov r13, rcx
 xor eax, eax
 call file_open
 test rax, rax
 js native_fault
 shr rdx, 3
 cmp r13, rdx
 jae file_read_fault
 sub rsp, 16
 mov r14, rsp
 xor r15d, r15d
1:
 mov rdi, rbx
 lea rsi, [r14+r15]
 mov edx, 8
 sub rdx, r15
 lea r10, [r15+r13*8]
 mov eax, 17 /* pread64 */
 syscall
 cmp rax, -4
 je 1b
 test rax, rax
 jle file_read_fault
 add r15, rax
 cmp r15, 8
 jb 1b
 mov r12, [rsp]
 add rsp, 16
 mov rdi, rbx
 mov eax, 3
 syscall
 mov rax, r12
 restore
file_read_fault:
 mov rdi, rbx
 mov eax, 3
 syscall
 jmp native_fault

.globl device_file_write
device_file_write:
 number
 index
 save
 mov r12, rax
 mov r13, rcx
 mov r14, rdx
 mov eax, 0x42 /* O_RDWR | O_CREAT */
 call file_open
 test rax, rax
 js 3f
 push r14
 mov r14, rsp
 xor r15d, r15d
1:
 mov rdi, rbx
 lea rsi, [r14+r15]
 mov edx, 8
 sub rdx, r15
 lea r10, [r15+r13*8]
 mov eax, 18 /* pwrite64 */
 syscall
 cmp rax, -4
 je 1b
 test rax, rax
 jle 2f
 add r15, rax
 cmp r15, 8
 jb 1b
2:
 add rsp, 8
 mov rdi, rbx
 mov eax, 3
 syscall
 xor eax, eax
 cmp r15, 8
 sete al
 restore
3:
 xor eax, eax
 restore

.globl device_file_delete
device_file_delete:
 number
 save
 call file_name
 mov edi, [rip+file_root]
 xor edx, edx
 mov eax, 263 /* unlinkat: removes entry itself, never a symlink target */
 syscall
 test rax, rax
 sete al
 movzx eax, al
 restore

.globl device_file_state
device_file_state:
 cmp rax, 2
 ja native_fault
 mov eax, 1 /* supported, ready, permission not required (root must open) */
 ret

.globl device_file_next
device_file_next:
 lea rdx, [rax+1]
 cmp rdx, 1000000000
 ja native_fault
 save
 mov rbp, rax /* lower bound */
 mov r13, 1000000000 /* smallest candidate */
 mov edi, [rip+file_root]
 lea rsi, [rip+dot]
 mov edx, 0xb0000 /* O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC */
 xor r10d, r10d
 mov eax, 257
 syscall
 test rax, rax
 js 8f
 mov r14, rax
 sub rsp, 4096
1: /* next batch */
 mov rdi, r14
 mov rsi, rsp
 mov edx, 4096
 mov eax, 217 /* getdents64 */
 syscall
 cmp rax, -4
 je 1b
 test rax, rax
 js 7f
 je 6f
 mov r15, rsp
 lea rdi, [rsp+rax]
2: /* validate record and bound every name read by d_reclen */
 mov rax, rdi
 sub rax, r15
 cmp rax, 20
 jb 7f
 movzx ecx, word ptr [r15+16]
 cmp ecx, 20
 jb 7f
 cmp rcx, rax
 ja 7f
 lea rsi, [r15+19]
 lea r8, [r15+rcx]
 xor r12d, r12d
 xor r9d, r9d
3:
 cmp rsi, r8
 jae 7f
 movzx eax, byte ptr [rsi]
 inc rsi
 sub eax, '0'
 cmp eax, 9
 ja 4f
 cmp r9d, 9
 jae 5f
 test r9d, r9d
 je 9f
 test r12, r12
 je 5f /* leading zero */
9:
 imul r12, r12, 10
 add r12, rax
 inc r9d
 jmp 3b
4:
 test r9d, r9d
 je 5f
 cmp eax, '.'-'0'
 jne 5f
 lea rax, [rsi+4]
 cmp rax, r8
 ja 5f
 cmp dword ptr [rsi], 0x00777861 /* axw\0 */
 jne 5f
 cmp r12, rbp
 jle 5f
 cmp r12, r13
 jae 5f
 /* file_open clobbers parser pointers; preserve them, flags O_RDONLY. */
 push rdi
 xor eax, eax
 call file_open
 test rax, rax
 js .Lnext_skip
 mov r13, r12
 mov rdi, rbx
 mov eax, 3
 syscall
.Lnext_skip:
 pop rdi
5:
 movzx ecx, word ptr [r15+16]
 add r15, rcx
 cmp r15, rdi
 jb 2b
 jmp 1b
6:
 mov r12, r13
 jmp 9f
7:
 mov r12, 1000000000 /* fail closed; no partial enumeration result */
9:
 add rsp, 4096
 mov rdi, r14
 mov eax, 3
 syscall
 mov r13, r12
8:
 mov rax, -1
 cmp r13, 1000000000
 je 9f
 mov rax, r13
9:
 restore

.section .rodata
dot: .asciz "."
.bss
.align 8
.globl file_root
file_root: .skip 8
file_name_scratch: .skip 24
file_name_end: .skip 1
.section .note.GNU-stack,"",@progbits
