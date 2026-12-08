/* Windows x64 device-file backend. AXIOM ABI: rax, rcx, rdx -> rax.
 * Handles and canonical relative names, never app-provided paths. Single thread.
 * Windows API frames include shadow space and preserve every nonvolatile register.
 */
.intel_syntax noprefix
.text
.macro enter, size=392
 push rbx
 push rbp
 push rsi
 push rdi
 push r12
 push r13
 push r14
 push r15
 sub rsp, \size
.endm
.macro leave, size=392
 add rsp, \size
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
/* Number -> Unicode name pointer rax, byte length edx; called within saved frame. */
file_name:
 lea rsi, [rip+file_name_end]
 mov word ptr [rsi], 0
 sub rsi, 8
 movabs rdx, 0x007700780061002e
 mov [rsi], rdx
 mov ecx, 10
1:
 xor edx, edx
 div rcx
 add dx, '0'
 sub rsi, 2
 mov [rsi], dx
 test rax, rax
 jne 1b
 lea rdx, [rip+file_name_end]
 sub rdx, rsi
 mov rax, rsi
 ret

/* r12 number, r14 0 read / 1 write / 2 delete. Returns rax handle (0 failure),
 * rdx byte length. All opens are relative to the launcher's pinned root.
 */
file_open:
 enter
 mov rax, r12
 call file_name
 mov [rsp+176], dx /* UNICODE_STRING Length */
 mov [rsp+178], dx /* MaximumLength: no terminator counted */
 mov [rsp+184], rax
 mov qword ptr [rsp+128], 48 /* OBJECT_ATTRIBUTES.Length and padding */
 mov rax, [rip+file_root]
 mov [rsp+136], rax
 lea rax, [rsp+176]
 mov [rsp+144], rax
 mov qword ptr [rsp+152], 0x40 /* OBJ_CASE_INSENSITIVE */
 mov qword ptr [rsp+160], 0
 mov qword ptr [rsp+168], 0
 mov qword ptr [rsp+192], 0 /* IO_STATUS_BLOCK */
 mov qword ptr [rsp+200], 0
 mov qword ptr [rsp+208], 0
 lea rcx, [rsp+208] /* handle */
 mov edx, 0x100081 /* SYNCHRONIZE | READ_DATA | READ_ATTRIBUTES */
 cmp r14, 1
 jne 1f
 or edx, 2 /* WRITE_DATA */
1:
 cmp r14, 2
 jne 2f
 mov edx, 0x110080 /* DELETE | SYNCHRONIZE | READ_ATTRIBUTES */
2:
 lea r8, [rsp+128]
 lea r9, [rsp+192]
 mov qword ptr [rsp+32], 0 /* AllocationSize */
 mov qword ptr [rsp+40], 0x80 /* FILE_ATTRIBUTE_NORMAL */
 mov qword ptr [rsp+48], 0 /* exclusive share: no replacement while open */
 mov qword ptr [rsp+56], 1 /* FILE_OPEN */
 cmp r14, 1
 jne 3f
 mov qword ptr [rsp+56], 3 /* FILE_OPEN_IF */
3:
 mov qword ptr [rsp+64], 0x200020 /* OPEN_REPARSE_POINT | SYNCHRONOUS_IO_NONALERT */
 mov qword ptr [rsp+72], 0
 mov qword ptr [rsp+80], 0
 call [rip+iat_NtCreateFile]
 test eax, eax
 js 8f
 cmp eax, 0x103 /* STATUS_PENDING cannot supply final metadata */
 jne .Lopened
 mov rcx, [rsp+208]
 test rcx, rcx
 je 8f
 call [rip+iat_CloseHandle]
 jmp 8f
.Lopened:
 mov rbx, [rsp+208]
 mov rcx, rbx
 call [rip+iat_GetFileType]
 cmp eax, 1 /* FILE_TYPE_DISK */
 jne 7f
 mov rcx, rbx
 lea rdx, [rsp+224]
 call [rip+iat_GetFileInformationByHandle]
 test eax, eax
 je 7f
 mov eax, [rsp+224]
 cmp r14, 2
 je 4f
 test eax, 0x410 /* directory or reparse point */
 jne 7f
 cmp dword ptr [rsp+264], 1 /* hard-link count */
 jne 7f
 mov edx, [rsp+256] /* high size */
 shl rdx, 32
 mov eax, [rsp+260] /* low size */
 or rdx, rax
 cmp rdx, 8388608
 ja 7f
 test dl, 7
 jne 7f
 jmp 6f
4: /* deletion may remove a reparse entry itself, never a normal directory */
 test eax, 0x10
 je 5f
 test eax, 0x400
 je 7f
5:
 xor edx, edx
6:
 mov rax, rbx
 leave
7:
 mov rcx, rbx
 call [rip+iat_CloseHandle]
8:
 xor eax, eax
 leave

.globl device_file_size
device_file_size:
 number
 enter
 mov r12, rax
 xor r14d, r14d
 call file_open
 test rax, rax
 je 1f
 mov r13, rdx
 shr r13, 3
 mov rcx, rax
 call [rip+iat_CloseHandle]
 mov rax, r13
 leave
1:
 mov rax, -1
 leave

.globl device_file_read
device_file_read:
 number
 index
 enter
 mov r12, rax
 mov r13, rcx
 xor r14d, r14d
 call file_open
 test rax, rax
 je native_fault
 mov rbx, rax
 shr rdx, 3
 cmp r13, rdx
 jae file_read_fault
 mov rcx, rbx
 lea rdx, [r13*8]
 xor r8d, r8d
 xor r9d, r9d
 call [rip+iat_SetFilePointerEx]
 test eax, eax
 je file_read_fault
 xor r15d, r15d
1:
 mov rcx, rbx
 lea rdx, [rsp+280+r15]
 mov r8d, 8
 sub r8d, r15d
 lea r9, [rsp+288]
 mov dword ptr [rsp+288], 0
 mov qword ptr [rsp+32], 0
 call [rip+iat_ReadFile]
 test eax, eax
 je file_read_fault
 mov eax, [rsp+288]
 test eax, eax
 je file_read_fault
 add r15, rax
 cmp r15, 8
 ja file_read_fault
 jb 1b
 mov r15, [rsp+280]
 mov rcx, rbx
 call [rip+iat_CloseHandle]
 mov rax, r15
 leave
file_read_fault:
 mov rcx, rbx
 call [rip+iat_CloseHandle]
 jmp native_fault

.globl device_file_write
device_file_write:
 number
 index
 enter 1416
 mov r12, rax
 mov r13, rcx
 mov [rsp+280], rdx
 mov r14d, 1
 call file_open
 test rax, rax
 je 3f
 mov rbx, rax
 mov r12, rdx /* old length */
 shl r13, 3 /* requested byte offset */
 cmp r13, r12
 jbe .Lwrite_position
 /* Explicitly zero a gap: do not depend on unspecified extension contents. */
 mov r15, r13
 sub r15, r12
 lea rdi, [rsp+392]
 xor eax, eax
 mov ecx, 128
 rep stosq
 mov rcx, rbx
 mov rdx, r12
 xor r8d, r8d
 xor r9d, r9d
 call [rip+iat_SetFilePointerEx]
 test eax, eax
 je 2f
.Lzero_gap:
 mov rcx, rbx
 lea rdx, [rsp+392]
 mov r8d, 1024
 cmp r15, r8
 cmovb r8, r15
 mov r12, r8 /* requested transfer */
 lea r9, [rsp+288]
 mov dword ptr [rsp+288], 0
 mov qword ptr [rsp+32], 0
 call [rip+iat_WriteFile]
 test eax, eax
 je 2f
 mov eax, [rsp+288]
 test eax, eax
 je 2f
 cmp rax, r12
 ja 2f
 sub r15, rax
 jne .Lzero_gap
.Lwrite_position:
 mov rcx, rbx
 mov rdx, r13
 xor r8d, r8d
 xor r9d, r9d
 call [rip+iat_SetFilePointerEx]
 test eax, eax
 je 2f
 xor r15d, r15d
1:
 mov rcx, rbx
 lea rdx, [rsp+280+r15]
 mov r8d, 8
 sub r8d, r15d
 lea r9, [rsp+288]
 mov dword ptr [rsp+288], 0
 mov qword ptr [rsp+32], 0
 call [rip+iat_WriteFile]
 test eax, eax
 je 2f
 mov eax, [rsp+288]
 test eax, eax
 je 2f
 add r15, rax
 cmp r15, 8
 ja 2f
 jb 1b
 mov rcx, rbx
 call [rip+iat_CloseHandle]
 mov eax, 1
 leave 1416
2:
 mov rcx, rbx
 call [rip+iat_CloseHandle]
3:
 xor eax, eax
 leave 1416

.globl device_file_delete
device_file_delete:
 number
 enter
 mov r12, rax
 mov r14d, 2
 call file_open
 test rax, rax
 je 1f
 mov rbx, rax
 mov rcx, rax
 mov edx, 4 /* FileDispositionInfo */
 mov byte ptr [rsp+280], 1
 lea r8, [rsp+280]
 mov r9d, 1
 call [rip+iat_SetFileInformationByHandle]
 mov r12d, eax
 mov rcx, rbx
 call [rip+iat_CloseHandle]
 test eax, eax
 setne al
 test r12d, r12d
 setne dl
 and al, dl
 movzx eax, al
 leave
1:
 xor eax, eax
 leave

.globl device_file_state
device_file_state:
 cmp rax, 2
 ja native_fault
 mov eax, 1 /* root provisioning and authority belong to the launcher */
 ret

.globl device_file_next
device_file_next:
 lea rdx, [rax+1]
 cmp rdx, 1000000000
 ja native_fault
 enter 3464 /* frame + 3072-byte batch, below Windows stack-probe threshold */
 mov rbp, rax
 mov r13, 1000000000
 mov qword ptr [rsp+296], 1 /* RestartScan */
1:
 mov rcx, [rip+file_root]
 xor edx, edx
 xor r8d, r8d
 xor r9d, r9d
 lea rax, [rsp+192]
 mov [rsp+32], rax
 lea rax, [rsp+392]
 mov [rsp+40], rax
 mov qword ptr [rsp+48], 3072
 mov qword ptr [rsp+56], 12 /* FileNamesInformation */
 mov qword ptr [rsp+64], 0
 mov qword ptr [rsp+72], 0
 mov rax, [rsp+296]
 mov [rsp+80], rax
 call [rip+iat_NtQueryDirectoryFile]
 cmp eax, 0x80000006 /* STATUS_NO_MORE_FILES */
 je 7f
 test eax, eax
 jne 8f
 mov qword ptr [rsp+296], 0
 mov rdx, [rsp+200] /* IoStatusBlock.Information, actual bytes returned */
 test rdx, rdx
 je 8f
 cmp rdx, 3072
 ja 8f
 lea r15, [rsp+392]
 lea rax, [r15+rdx]
 mov [rsp+304], rax /* batch end */
2:
 mov rdx, [rsp+304]
 sub rdx, r15
 cmp rdx, 12
 jb 8f
 mov eax, [r15] /* next offset */
 test eax, eax
 je 3f
 cmp eax, 12
 jb 8f
 cmp rax, rdx
 jae 8f
 test al, 3
 jne 8f
 mov rdx, rax /* name bounded by this record, not next record */
3:
 mov ecx, [r15+8]
 test cl, 1
 jne 8f
 lea rax, [rcx+12]
 cmp rax, rdx
 ja 8f
 cmp ecx, 10 /* one digit + .axw */
 jb 6f
 cmp ecx, 26 /* at most nine digits + .axw */
 ja 6f
 shr ecx, 1
 sub ecx, 4
 cmp ecx, 1
 je 4f
 cmp word ptr [r15+12], '0'
 je 6f
4:
 lea rsi, [r15+12]
 xor r12d, r12d
5:
 movzx eax, word ptr [rsi]
 add rsi, 2
 sub eax, '0'
 cmp eax, 9
 ja 6f
 imul r12, r12, 10
 add r12, rax
 dec ecx
 jne 5b
 movabs rax, 0x007700780061002e
 cmp [rsi], rax
 jne 6f
 cmp r12, rbp
 jle 6f
 cmp r12, r13
 jae 6f
 xor r14d, r14d
 call file_open
 test rax, rax
 je 6f
 mov r13, r12
 mov rcx, rax
 call [rip+iat_CloseHandle]
6:
 mov eax, [r15]
 test eax, eax
 je 1b
 add r15, rax
 jmp 2b
7:
 mov rax, r13
 cmp rax, 1000000000
 jne 9f
8:
 mov rax, -1
9:
 leave 3464

.bss
.align 16
.globl file_root
file_root: .skip 8
file_name_scratch: .skip 32
file_name_end: .skip 2
.section .note.GNU-stack,"",@progbits
