# Where the code lives

The code of AXIOM and of the website lives on our own server, at `https://exonoms.com/code/` (owner, 28 December 2026).
Everyone can read AXIOM there; the website's repository needs a key. GitHub keeps an automatic copy of AXIOM's `main`,
for its free tests on real Windows, ARM and Android machines and as an extra backup.

| | Address |
|---|---|
| AXIOM | `https://exonoms.com/code/axiom.git` |
| The website | `https://exonoms.com/code/website.git` |
| App downloads | `https://exonoms.com/code/files/procrastinate.apk`, and the other names in `filelist()` of the website's `deploy/runner/runner.axc` |

Every branch, tag and old pull request came along. An old pull request N is the branch `refs/pull/N/head`.

## Change something

1. Push your work to a branch of your own, as often as you like: `git push https://exonoms.com/code/axiom.git HEAD:refs/heads/claude/my-change`
2. Is it finished? Merge the newest `main` into it, and push it as `ready/` with a name:
   `git push https://exonoms.com/code/axiom.git HEAD:refs/heads/ready/my-change`
3. Ask for a look, or wait up to 15 minutes: `curl -X POST https://exonoms.com/api/release/check`
4. Read the answer: `curl https://exonoms.com/code/status/axiom/ready-my-change.txt` (a `/` in the name becomes `_`)

The server joins the change with `main` beside `main`, tests that, and only then moves `main`. Nobody can push to `main`.
The first line of the answer is the result, the second the reason, and the test output follows:

| First line | Meaning |
|---|---|
| `testing` | busy |
| `merged` and a commit | it is on `main` |
| `conflict` | it does not fit on `main`; merge `main` into the branch, solve it and push `ready/` again |
| `failed` | a check failed; correct it and push `ready/` again |
| `waiting` | the server has no room now; it tries again by itself |

The checks are: no code in another language, the compiler builds itself, and the tests written in EXONOMS (native and WebAssembly),
plus the company's own tests and the registry's when those are touched. They run on emulated ARM.

## The tests on GitHub

After every change the server copies `main` to GitHub. There the workflows for Windows, ARM64 and Android run on real machines.
They test **after** the change is on `main`, so look at them after a change that touches those parts:
`gh api 'repos/Perry3Dnl/AXIOM/commits/main/check-runs?per_page=100' --jq '.check_runs[]|[.name,.conclusion]|@tsv'`.
Whether the copy arrived is in `https://exonoms.com/code/status/axiom/copy.txt`. A change of a file in `.github/workflows/`
can be refused by GitHub; then someone with GitHub access pushes `main` there once.

**Who can only work on GitHub**, like ChatGPT, pushes a branch `ready/NAME` to the copy. The server fetches it, and it goes through
the same tests as `ready/github-NAME`. Do not merge pull requests on GitHub: that `main` is only a copy.
