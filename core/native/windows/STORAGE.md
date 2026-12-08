# Windows x64 numbered storage milestone

Status (2026-12-07): implemented; PE builds and local API-model checks pass on
x86-64 Linux. **Not executed on Windows or Wine.** This is a headless storage probe,
separate from `app.py`'s UI loop. Windows UI apps still reject device-file effects.
Do not treat this branch as verified Windows storage parity.

`files.S` implements the shared `device_file_size/read/write/delete/next/state`
interface. It is assembled directly into machine code; the PE contains no C
runtime, interpreter, generated C or Python. `storage-model.c` is test-only and
is never linked into the PE. Compilation and PE packing are transitional shell/
Python tooling, using the existing scalar compiler, x64 emitter and PE writer.
No opcode, language ABI, permanent Python file or CI workflow is added.

Build both common AXIOM fixtures on the Linux development host:

```sh
mkdir -p build
TMPDIR="$PWD/build" sh core/native/windows/build-storage.sh \
  core/native/device/storage_contract.axc build/storage-contract.exe
TMPDIR="$PWD/build" sh core/native/windows/build-storage.sh \
  core/native/device/storage_restart.axc build/storage-restart.exe
```

On Windows x64, run the checked-in PowerShell smoke check:

```powershell
powershell -File core/native/windows/check-storage.ps1 `
  -ContractExe build/storage-contract.exe -RestartExe build/storage-restart.exe
```

The script provisions a temporary directory with an explicit current-user ACL,
runs the common AXIOM source, independently decodes disk bytes and starts a fresh
AXIOM process to verify persistence. The script itself is unexecuted here. Before
claiming parity, also execute target tests for reparse entries, denied ACLs,
malformed files, maximum indices, repeated directory batches and handle cleanup.
No automatic CI dispatch or Windows execution is implied by a successful build.

## Host calls and containment

`storage-entry.S` parses exactly one root-directory argument, opens it with
`CreateFileW` using `FILE_FLAG_BACKUP_SEMANTICS|FILE_FLAG_OPEN_REPARSE_POINT`,
requires directory attributes and rejects a reparse root. The caller must select
and provision the correct private app directory and ACL. This launcher does not
select `%LOCALAPPDATA%`, validate arbitrary inherited ACLs or request elevation.
It invokes `ui_init` once; native slot 0 becomes the process exit status. Faults
exit 70. There is no frame loop or input dispatch.

Numbered names are generated internally as single Unicode components `<n>.axw`.
`NtCreateFile` resolves them relative to the pinned directory handle, with
`FILE_OPEN_REPARSE_POINT` and synchronous I/O. It grants no share access on data
handles. Metadata from that same handle must identify a disk file, without reparse
or directory attributes, with one hard link and a whole-word length at most 8 MiB.
No check-then-open full path is used. Reads and writes never dereference a reparse
target. Deletion instead opens the entry itself with DELETE authority and sets
`FileDispositionInfo` on that handle, allowing a reparse entry to be removed.
Ordinary directories are refused. Actual NTFS deletion behavior remains a target
validation requirement.

Reads and writes loop over short successful transfers; failures produce the shared
fault/refusal result. Writing beyond EOF explicitly fills the gap with zero blocks
before the word, independent of the filesystem's extension behavior. Partial I/O
can leave a created file or partial write; operations are not transactions and do
not promise power-loss durability. Later operations reject incomplete word lengths.
`NtCreateFile` informational success is accepted; a pending result is not consumed
as completed I/O. Enumeration uses `NtQueryDirectoryFile(FileNamesInformation)`,
validates record/name bounds and selects the smallest numeric successor. Errors
return -1 rather than a partial candidate.

This probe serializes calls and reuses scratch storage; it is not thread-safe.
An external mutation can make a later size/read fail or change enumeration results.
It does not provide a filesystem snapshot or isolation from another process with
the same OS authority. No global current-directory change occurs.

## Local evidence and its limits

```sh
sh core/native/windows/check-storage.sh
sh core/native/linux/check-storage.sh
```

The first command runs **Windows file-routine machine code on Linux**, linked only
for testing against Microsoft-x64-ABI models backed by real POSIX files. It checks
the same AXIOM source, independently decoded bytes, persistence, canonical and
multi-batch enumeration, limits, unsafe entries, malformed lengths and failures.
Models validate host-call argument layouts, root handles, flags and structures;
force short reads/writes; poison implicit gap extension; inject failed calls,
malformed directory records, informational success and pending status. An assembly
wrapper checks all nonvolatile integer registers; success checks zero leaked data
handles. Removed zero-fill and reparse guards are detected by mutation tests.

The model launcher enforces Linux private-root checks. It does **not** execute or
validate the PE's Windows command-line/ACL/loader behavior. POSIX models cannot
establish Windows sharing, NTFS, reparse, ACL or native API correctness.

Separate PE checks verify deterministic bytes, imports, NX/ASLR flags and unwind
records for every saved-register wrapper (including argument checks before the
frame) and AXIOM frames. Real rebasing and OS unwinding remain unverified. The
Linux suite also passes after extracting the shared compiler bootstrap.

Authoritative API contracts consulted:

- [NtCreateFile](https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntcreatefile)
- [NtQueryDirectoryFile](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/ntifs/nf-ntifs-ntquerydirectoryfile)
- [BY_HANDLE_FILE_INFORMATION](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/ns-fileapi-by_handle_file_information)
