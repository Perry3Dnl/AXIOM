# Starting programs and reading arguments

Status: implemented in native Linux ARM64 executables built by `axs` (2026-12-16, roadmap
`tools.009`). The checker (`compiler/axc.py`) knows both forms. Other targets refuse them.

These two capabilities let an AXIOM program drive other programs. The first user is the AXIOM
tool server for AI models (`tools/mcp/axiom_mcp.axc`), which runs the checker and the native
compilers. Until now that needed a Python program.

## run_process

```text
run_process(path:Text, args:Seq[Text], input:Text) : {exit:I, out:Text, err:Text}
    !Deny !Io !Parse  @Proc
```

- Starts the operating-system program at `path` with the arguments `args`. There is no search
  along `PATH`: give a full path (`/usr/bin/env` looks a name up when that is wanted). The program's
  own name is `argv[0]`, and `args` follow it.
- `input` is the program's whole standard input. The call waits until the program ends.
- `exit` is its exit code (0 to 255). When a signal ended it, `exit` is minus the signal number
  (`-9` for SIGKILL), as in most process APIs.
- `out` and `err` are everything it wrote to standard output and standard error. Both are decoded
  as UTF-8. Bytes that are not UTF-8 give `!Parse`.
- `!Io`: the path is empty, has a NUL inside, or is not an executable file. An argument with a NUL
  inside is `!Io` too. If the program cannot be loaded after all (`execve` fails in the child), its
  exit code is 127 with no output.
- `!Deny`: the target has no processes. The engine (interpreter) and WebAssembly answer this,
  because execution is native only (`core/native/NATIVE_ONLY.md`).
- Effect `@Proc`. It is in the type of every function that starts a program, and in exported
  signatures, so a reader sees which code can do it. Starting a program hands it this program's
  environment and current folder. It is not a sandbox: the started program can do whatever the
  operating system lets the user do.

There is no time limit inside the call. To limit a program's time, start it through `timeout`
(`run_process("/usr/bin/timeout", ["10", prog], input)`). Exit 124 then means the limit was reached.

## program_args

```text
program_args() : Seq[Text]   !Parse  @Env
```

These are the command-line arguments the program was started with, without its own name. An
argument that is not UTF-8 gives `!Parse`. Effect `@Env`, the same effect as `offers`.

## How it works (axs, Linux ARM64)

- At entry, the program keeps the stack pointer it was started with, which points at `argc`, `argv`
  and `envp`. It is stored at 0x10000800, after the free lists. `program_args` reads `argv`.
- `run_process` is AXIOM in the prelude over three machine routines:
  - `__spawn(strings, input)` creates three anonymous memory files (`memfd_create`) for stdin,
    stdout and stderr and writes the input into the first. It checks `faccessat(X_OK)`, then
    `clone(SIGCHLD)`. The child moves the memory files to 0, 1 and 2 (`dup3`) and calls `execve`
    with the parent's environment. The parent waits (`wait4`, retried on EINTR) and answers the wait
    status and the two output descriptors.
  - The prelude reads both outputs through `/proc/self/fd/N` with the ordinary file reader.
  - `__close(fd)` closes them.
- Memory files cannot fill up the way pipes can. A program that writes a lot while its input is
  still unread cannot deadlock against this program, and nothing is left on disk.

## Evidence

`compiler/tests/axs/proc_*_test.axc` check the following (native ARM64; each must be refused for WebAssembly):

- `echo` with arguments
- `cat` echoing its input
- `sh` with output on both streams and exit code 7
- a program killed by signal 9
- a path that does not exist (`!Io`, exit 1)
- 300 starts in one program (no descriptor leak)
- `program_args` with spaces and UTF-8

The tool server's `--self-check` runs every guide example through these capabilities.
