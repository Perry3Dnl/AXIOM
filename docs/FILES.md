# Files: the semantic contract

This is the contract every target follows for `@File[path]`, `@Bytes[path]`, `>File[path]`,
`@Dir[path]` and the file management calls `make_dir`, `remove_file`, `remove_dir` and `rename`
(manual §7). The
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

## Binary files: `@Bytes[path]`

- `@Bytes[path] : Bytes` (`Seq[U8]`) is one read of the whole file, its bytes as they are: no
  decoding, so it never fails with `!Parse`. Same path rules, same `!Io`/`!Deny` and limits as
  `@File`. Together with `>File[path] bytes` a program can read, change and write any file format
  (images, archives, its own formats) in AXIOM itself.

## Folders: `@Dir[path]`

- `@Dir[path] : Seq[Text]` is one listing of the folder at `path`, with the effect `@File` (the
  same authority as reading a file). The path rules above apply.
- Every name in the folder except `.` and `..`, sorted by its UTF-8 bytes (that is code point
  order; a name comes before the longer names it starts). A name ends in `/` when the folder entry
  says it is a folder; a symbolic link is listed as a plain name, never followed.
- `!Io` when `path` is missing or not a folder, or the listing cannot be read (on axs ARM64: its raw
  entries need more than 1 MiB, about 25,000 names). `!Deny` when access is refused or the host
  offers no folders. `!Parse` when a name is not valid UTF-8: such a name is never altered or
  skipped.
- Like every observation it is an access attempt: two listings of the same folder are never
  assumed equal. Record/replay stores the path and the names (trace event `dlist`).
- Known limit: the folder flag comes from the entry type the system reports (`d_type`); on the rare
  file systems that report no type, folders are listed without `/`.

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

## Managing files and folders

Each is one system call, a `>File` effect and answers `()`. `!Io` when it cannot be done,
`!Deny` when access is refused. Path rules as above.

| Call | Does | `!Io` when |
|---|---|---|
| `make_dir(path)` | makes one folder (mode 0755 less the umask) | anything is already at `path`, or the parent folder is missing |
| `remove_file(path)` | removes one file; a symbolic link itself, never its target | missing, or a folder |
| `remove_dir(path)` | removes one empty folder | missing, not a folder, or not empty |
| `rename(from, to)` | renames or moves a file or folder in one atomic step; a file at `to` is replaced | `from` missing, `to` in a missing folder, a folder onto a non-empty folder, across file systems |

There is no recursive remove: a program removes what `@Dir` lists, one name at a time, so every
removal is visible in its own code.

## Where it is implemented

| Target | Reading (`@File`, `@Bytes`) | Folders | Writing |
|---|---|---|---|
| Engine console host (`axiom_adapter/console_host.c`, `axiom_vm2.c`) | `read_file` | `list_dir` (`readdir`); the engine checks UTF-8 and sorts (opcode 86 `DLIST`) | `write_file`: `path.tmp`, `fsync`, `rename`, `remove` on failure |
| axs, Linux ARM64 executables (`core/native/self/axs.axc`) | prelude `rt_path`, `rt_fileread`; routine `readfile` | routine `readfile` kind 1: `openat` with `O_DIRECTORY`, `getdents64`; prelude `rt_dirlist` reads the records, sorts (merge sort) and decodes | prelude `rt_path`, `rt_filewrite`; routine `writefile`: `openat`, `write`, `fsync`, `close`, `renameat`, `unlinkat` on failure |
| axs, WebAssembly under node (`web/wasm/run.mjs`, `axiom-wasm.mjs`) | `read` | `list` (`readdirSync`), handed over as the same `linux_dirent64` records | `save`: same steps as the console host |

Management calls: engine opcode 87 `FOP` and host `file_op` (`mkdir`, `unlink`, `rmdir`,
`rename`; trace event `fop`, replay never touches the disk); axs ARM64 routine `fileop`
(`mkdirat`, `unlinkat`, `unlinkat` with `AT_REMOVEDIR`, `renameat`); WebAssembly import
`axiom.fileop` (`run.mjs`: node's `mkdirSync`, `unlinkSync`, `rmdirSync`, `renameSync`; `run.html`
removes and renames its loaded files). `@Bytes`: engine opcode 88 `BREAD` over `read_file`; axs reads
with the same routine as `@File` and skips the decoding.

Windows: the console host offers no folder listing or management calls yet (`!Deny` there). The browser page
`web/wasm/run.html` lists its loaded files as the one folder `.`.

## Evidence

Each case is a program in `compiler/tests/axs` (`#fresh`: it runs in an empty folder of its own).
`axiom-test` runs it as an ARM64 executable written by axs (under qemu-aarch64 off ARM64) and as
WebAssembly under node, and checks its output. After every run it also checks the folder: files that
must not exist (`#absent`) and files that must keep their bytes (`#kept`). Until 12-24 a Python harness
also compared each case with the interpreter.

| Case | What it shows |
|---|---|
| `stdin-and-files` | write, then read back the same text |
| `file-replace` | a shorter write replaces a longer file completely; no `keep.txt.tmp` is left |
| `file-failed-replace` | a write to `.` (a folder) is `!Io`; `keep.txt` keeps its bytes and no `..tmp` is left |
| `file-nul-path`, `file-nul-read` | a path with a NUL inside is `!Io`; no file `a` is created |
| `file-empty-path`, `missing-file` | `!Io` |
| `file-bad-utf8` | a file holding byte 255 is `!Parse` when read as Text |
| `dir-list` | files and folders mixed, upper case, a space, a dot, `é`: the same sorted names with `/` on folders |
| `dir-empty` | an empty folder is the empty list |
| `dir-many` | 400 names in scrambled order come back sorted |
| `dir-missing`, `dir-of-file`, `dir-nul-path` | `!Io` |
| `dir-bad-name` | a folder holding a name with byte 255 is `!Parse` |
| `fs-manage` | make two folders, write, rename, list, read, remove all, make and remove again |
| `fs-make-existing`, `fs-make-no-parent` | `!Io`; nothing is made |
| `fs-remove-missing`, `fs-remove-folder-as-file`, `fs-remove-full-folder`, `fs-remove-file-as-folder` | `!Io`; the folder and its files stay |
| `fs-rename-replaces` | renaming onto an existing file replaces it; the old name is gone |
| `fs-rename-missing`, `fs-nul-path` | `!Io` |
| `bytes-read`, `bytes-of-text` | the exact bytes, including 0 and 255; `é` is two bytes |
| `bytes-copy` | a binary file copied byte for byte with `@Bytes` and `>File` |
| `bytes-missing`, `bytes-of-folder` | `!Io` |

Before this contract was written down, axs-built executables wrote `>File["a\0b"]` to the file
`a`, and left `..tmp` behind after the failed write to `.`; both now match the engine.
