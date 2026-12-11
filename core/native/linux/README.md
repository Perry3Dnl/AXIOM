# Direct Linux x86-64 numbered storage

Status: implemented and executed on x86-64 Linux, 2026-12-07. This is the first
headless storage milestone, not a Linux desktop window backend. Windows numbered
storage and Linux ARM64 remain unimplemented; their unsupported effects must still
fail compilation.

`files.S` implements the shared `device_file_size/read/write/delete/next/state`
interface as machine code making Linux system calls. AXIOM app code uses the same
names and effects as Android. There is no C runtime, interpreter, generated C,
new opcode or OS permission bypass. The process runs with its ordinary OS identity.

Run the independent local checks from the repository root:

```sh
sh core/native/linux/check-storage.sh
```

The check compiles and executes the common AXIOM fixture
`core/native/device/storage_contract.axc`, checks on-disk bytes independently,
then executes fresh processes for persistence and negative cases. It includes
multiple enumeration batches, maximum file/index values, malformed lengths,
symlinks, directories, FIFOs, hard links and invalid arguments. It adds no CI job.

To build just the fixture (bootstrap dependencies: Python, GNU as and ld):

```sh
mkdir -p build/private
chmod 700 build/private
TMPDIR="$PWD/build" sh core/native/linux/build-storage.sh \
  core/native/device/storage_contract.axc build/storage-contract
build/storage-contract "$PWD/build/private"
```

The common fixture expects an initially empty directory. It exits 0 on success;
an AXIOM fault exits 70. This headless driver calls `ui_init` once and uses native
slot 0 as the fixture's exit status. It does not call `ui_frame` or deliver input.
The builder accepts only file effects and the probe's small native capability set;
unsupported or undeclared effects fail compilation. Python is transitional build
glue and is absent from the ELF. The same fixture can be packaged by a future
Windows backend without changing its AXIOM source.

## Containment and failure contract

The launcher takes an explicit, pre-provisioned app directory, opens it with
`O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC`, checks the current effective UID owns it, and
rejects group/other access bits. The trusted launcher is responsible for selecting
the correct app directory; this milestone does not pick or create an XDG app root.
All subsequent opens and unlinks are relative to that pinned descriptor. The
process never changes its working directory. Replacing the directory's pathname
cannot redirect operations to a replacement directory.

Numbered entries use canonical decimal names without leading zeros and a `.axw`
suffix. Each data descriptor is opened without following symlinks, without blocking
on FIFOs, and checked by `fstat` before data access. Nonregular entries, shared hard
links, lengths not divisible by eight and files over 8 MiB are unusable. Enumeration
omits them. Deletion unlinks the numbered entry itself, including a symlink, and
never its target. Directories cannot be deleted with this operation.

Reads and writes retry interrupted transfers and continue short positive transfers
until one whole word is transferred. A missing, unusable, out-of-range or incomplete
read faults. A failed write returns 0. Writes are not transactions: partial data or
a newly created empty file can remain after an I/O failure. Subsequent operations
reject an incomplete final word; successful writes do not promise `fsync` durability
or recovery from power loss. Sparse gaps are zero-filled by the filesystem.
Enumeration failure returns -1, discarding any partial candidate.

Calls are serialized in this probe; scratch state is not thread-safe. Concurrent
external modification is outside snapshot guarantees: a size can change before a
read, enumeration observes files as it visits them, and a read then faults if its
word disappears. Open handles pin the checked object, preventing a later pathname
replacement from redirecting the read/write. This is app storage containment, not
a sandbox against another process with the same OS identity.

## Next

Implement the Windows equivalent with a trusted directory handle and reparse-point
checks, then run this same AXIOM fixture on Windows. Do not substitute full-path
check-then-open code or claim desktop parity from Linux results. Next Linux steps
are launcher-selected XDG app roots, ARM64 execution and window/lifecycle support.
