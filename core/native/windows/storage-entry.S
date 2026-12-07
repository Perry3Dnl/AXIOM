/* Headless Windows launcher. Caller provisions the app root and its ACL. */
.intel_syntax noprefix
.text
.globl entry
entry:
 push rbx
 push rbp
 push rsi
 push rdi
 push r12
 push r13
 push r14
 push r15
 sub rsp, 392
 call [rip+iat_GetCommandLineW]
 mov rcx, rax
 lea rdx, [rsp+112]
 call [rip+iat_CommandLineToArgvW]
 test rax, rax
 je native_fault
 mov r13, rax
 cmp dword ptr [rsp+112], 2
 jne native_fault
 mov rcx, [rax+8]
 mov edx, 0x100081 /* LIST_DIRECTORY | READ_ATTRIBUTES | SYNCHRONIZE */
 mov r8d, 3 /* share read/write; no delete */
 xor r9d, r9d
 mov qword ptr [rsp+32], 3 /* OPEN_EXISTING */
 mov qword ptr [rsp+40], 0x2200000 /* BACKUP_SEMANTICS | OPEN_REPARSE_POINT */
 mov qword ptr [rsp+48], 0
 call [rip+iat_CreateFileW]
 cmp rax, -1
 je native_fault
 mov [rip+file_root], rax
 mov rcx, r13
 call [rip+iat_LocalFree]
 mov rcx, [rip+file_root]
 lea rdx, [rsp+56]
 call [rip+iat_GetFileInformationByHandle]
 test eax, eax
 je native_fault
 mov eax, [rsp+56]
 test eax, 0x400
 jne native_fault
 test eax, 0x10
 je native_fault
 call axiom_init
 xor eax, eax
 call native_get
 mov r12, rax
 mov rcx, [rip+file_root]
 call [rip+iat_CloseHandle]
 mov rcx, r12
 call [rip+iat_ExitProcess]
 ud2
.globl native_fault
native_fault:
 and rsp, -16
 sub rsp, 32
 mov ecx, 70
 call [rip+iat_ExitProcess]
 ud2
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
