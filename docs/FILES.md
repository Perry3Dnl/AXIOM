# Files: the semantic contract

This is the contract every target follows for `@File[path]` and `>File[path]` (manual §7). The
numbered word files of UI apps (`device_file_*`) have their own contract in
`core/native/device/INTERFACE.md`.

## Paths

- A path is Text, passed to the system as its UTF-8 bytes, relative to the program's current folder
  or absolute.
- A path that cannot name a file is `!Io` before anything is touched: the empty path, and a path
  with a NUL character inside. A NUL never shortens a path into the name of another file.

## Reading: `@File[path]`

- One read of the whole file. `!Io` when it cannot be read (missing, a folder, the host's size
  limit), `!Deny` when access is refused or the host offers no files.
- The bytes are decoded strictly as UTF-8, by the same rule as `dec(Utf8, …)`: overlong forms,
  surrogates, values above U+10FFFF, stray continuation bytes and cut-off sequences are `!Parse`.
  Malformed input is never repaired or partly returned.

## Writing: `>File[path] value`

- Text is written as UTF-8, Bytes (`Seq[U8]`) as they are. The whole file is replaced.
- Atomic replacement: the bytes go into `path.tmp` (created or truncated), which is flushed to
  storage (`fsync`) and closed, then renamed over `path`. A reader sees the old file or the new one,
  never a mix or a half-written file.
- On any failure (the temporary file cannot be written, flushed or closed, or the rename fails, for
  example because `path` is a folder) the temporary file is removed, `path` keeps its old contents,
  and the write is `!Io` (`!Deny` when access is refused).
- Known limits: `path.tmp` is a fixed sibling name, so a file of that name is overwritten by a
  write to `path`; the rename is not followed by a flush of the folder, so after a power loss the
  folder may still show the old file (never a broken one).

## Where it is implemented

| Target | Reading | Writing |
|---|---|---|
| Engine console host (`axiom_adapter/console_host.c`, `axiom_vm2.c`) | `read_file` | `write_file`: `path.tmp`, `fsync`, `rename`, `remove` on failure |
| axs, Linux ARM64 executables (`core/native/self/axs.axc`) | prelude `rt_path`, `rt_fileread`; routine `readfile` | prelude `rt_path`, `rt_filewrite`; routine `writefile`: `openat`, `write`, `fsync`, `close`, `renameat`, `unlinkat` on failure |
| axs, WebAssembly under node (`web/wasm/run.mjs`) | `read` | `save`: same steps as the console host |

## Evidence

`core/native/self/test_axs.py` runs each case on the engine, as an ARM64 executable written by axs
(under qemu-aarch64 off ARM64) and as WebAssembly under node, and compares the three. After every
run it also checks the folder: files that must not exist and files that must keep their bytes.

| Case | What it shows |
|---|---|
| `stdin-and-files` | write, then read back the same text |
| `file-replace` | a shorter write replaces a longer file completely; no `keep.txt.tmp` is left |
| `file-failed-replace` | a write to `.` (a folder) is `!Io`; `keep.txt` keeps its bytes and no `..tmp` is left |
| `file-nul-path`, `file-nul-read` | a path with a NUL inside is `!Io`; no file `a` is created |
| `file-empty-path`, `missing-file` | `!Io` |
| `file-bad-utf8` | a file holding byte 255 is `!Parse` when read as Text |

Before this contract was written down, axs-built executables wrote `>File["a\0b"]` to the file
`a`, and left `..tmp` behind after the failed write to `.`; both now match the engine.
