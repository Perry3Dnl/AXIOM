# Company files

This folder holds the trusted catalog of company deliverables (`F-*.txt`) that `exco publish`
writes and that `exco files`, `exco download` and the owner dashboard's Files section read. The
stored bytes themselves live under `<root>/<files_dir>/` (control.txt `files_dir`, default `files/`
at the company root); only catalog records are records.

One record per deliverable:

    id: F-0001
    name: report.txt            plain file name shown to the owner
    path: report.txt            relative path inside the storage folder (plain names, no ..)
    item: W-0411                the work item that produced it
    date: 2026-12-23T11:02Z     when it was published
    sha: 4549...               SHA-256 of the stored bytes (hex)
    size: 18                    size in bytes
    expires: 2027-01-22T00:00Z  optional; empty means it never expires
    by: owner

Verification (`fv` in company/exco.axc) reads the stored bytes at call time and reports one state:

- ok — the bytes hash and size exactly as recorded; downloadable
- unsafe-path — the record's path is not a relative chain of plain names inside the storage folder
- missing — no file at the recorded path
- expired — the expiry time has passed
- changed — the stored bytes no longer hash to the recorded SHA-256
- oversized — the stored file is larger than control.txt files_max_bytes (default 50 MiB)
- size-mismatch — the stored size differs from the recorded size

Only `ok` entries download, and only the owner may download or publish:

    exco download F-0001 --by=owner --out=/tmp/report.txt
