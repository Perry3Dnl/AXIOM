#!/bin/sh
# Test only: execute the Windows file routines against Microsoft-ABI Linux models.
set -eu
[ "$#" -eq 2 ] || { echo 'usage: build-storage-model.sh SOURCE.axc OUTPUT' >&2; exit 2; }
root=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
work=$(mktemp -d "${TMPDIR:-.}/axiom-win-model.XXXXXX")
trap 'rm -rf "$work"' EXIT HUP INT TERM
sh "$root/core/native/device/compile-storage.sh" "$1" "$work/app.o"
as --64 -o "$work/files.o" "${AXIOM_STORAGE_MODEL_SOURCE:-$root/core/native/windows/files.S}"
cat > "$work/entry.S" <<'ASM'
.intel_syntax noprefix
.text
.globl storage_abi_check
storage_abi_check:
 push rbx
 push rbp
 push rsi
 push rdi
 push r12
 push r13
 push r14
 push r15
 sub rsp, 8
 mov ebx, 11
 mov ebp, 12
 mov r12d, 13
 mov r13d, 14
 mov r14d, 15
 mov r15d, 16
 mov esi, 17
 mov edi, 18
 call axiom_init
 cmp rbx, 11
 jne native_fault
 cmp rbp, 12
 jne native_fault
 cmp r12, 13
 jne native_fault
 cmp r13, 14
 jne native_fault
 cmp r14, 15
 jne native_fault
 cmp r15, 16
 jne native_fault
 cmp rsi, 17
 jne native_fault
 cmp rdi, 18
 jne native_fault
 add rsp, 8
 pop r15
 pop r14
 pop r13
 pop r12
 pop rdi
 pop rsi
 pop rbp
 pop rbx
 ret
.globl native_fault
native_fault:
 and rsp, -16
 mov edi, 70
 call _exit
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
ASM
as --64 -o "$work/entry.o" "$work/entry.S"
cc -std=c11 -O2 -Wall -Wextra -Werror -fno-pie -no-pie -Wl,-z,noexecstack \
  "$root/core/native/windows/storage-model.c" "$work/entry.o" "$work/app.o" "$work/files.o" -o "$2"
