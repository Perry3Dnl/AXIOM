# The server's own steps, for reading

The company's server runs a few bash scripts that belong to the owner (money limits, keys, the
worker boxes, STOP AND CHECK, the hidden measure, building and rolling back). Around them are steps
that only decide what work to add. Those move here, into EXONOMS, written by the company:
`company/steps.axc` (its header says what it may print). The server builds it from each new AXIOM
main, runs it in a closed box on a copy of the records, and does what it prints after checking
each line. When it prints `replaces<TAB>NAME`, the server skips its own bash step NAME.

Below are the bash steps it may replace today, exactly as the server runs them. `exco_as manager
item ...` there is one `exco<TAB>item<TAB>...` line from steps.axc. `recovery_field FILE KEY` is
the value of the first `KEY: ` line of a record; `maint_obj` is the open objective of kind
maintenance (O-0011). The records copy has the folders items/, contributions/, suggestions/ and
objectives/, one `ID.txt` file per record.

## tests_scan

```bash
tests_scan() {
  local f id cid cf obj files t
  local records="$base/state/records/items"
  for f in $(grep -lx 'pr_state: merged' "$records"/W-*.txt 2>/dev/null); do
    grep -qx 'state: verified' "$f" || continue
    grep -Eq '^scope: (tests-for|verification-for|recovery-for):' "$f" && continue
    id="$(basename "$f" .txt)"; [[ "$id" =~ ^W-[0-9]{4,8}$ ]] || continue
    grep -lFx "scope: tests-for:$id" "$records"/W-*.txt >/dev/null 2>&1 && continue
    cid="$(recovery_field "$f" verified_by)"; [[ "$cid" =~ ^C-[0-9]{4,8}$ ]] || continue
    cf="$base/state/records/contributions/$cid.txt"
    files="$(sed -n 's/^reflection: .*no tests in the change for: \([^;]*\);.*/\1/p' "$cf" 2>/dev/null | head -n1 | tr -cd 'A-Za-z0-9_./: -' | cut -c1-400 || true)"
    [ -n "$files" ] || continue
    obj="$(recovery_field "$f" objective)"; [[ "$obj" =~ ^O-[0-9]{4,8}$ ]] || continue
    grep -qx 'state: open' "$base/state/records/objectives/$obj.txt" 2>/dev/null || continue
    # Each target is FILE or FILE:DEFINITION (a changed definition of a module); the score uses them.
    local -a targets=(); for t in $files; do (( ${#targets[@]} < 6 )) && targets+=("--scope=test-target:$t"); done
    exco_as manager item "--objective=$obj" "--title=Write tests for $id" "--scope=tests-for:$id" "${targets[@]}" "--cost=20" \
      "--intent=Write EXONOMS tests (axiom.test, files ending in _test.axc) for the code that $id changed (FILE or FILE:DEFINITION): $files. The tests run on AXIOM main, which holds that change, and must fail when the changed definitions are wrong. Change only test files; if a test shows a real bug, say so in the result and leave the code as it is." \
      "--accept=New or extended _test.axc files cover the definitions $id changed in $files and pass on AXIOM main" \
      "--accept=The company's own run of the tests, without a model, passes" || true
  done
  return 0
}
```

## vote_scan

```bash
vote_scan() {
  local f sid n open i st obj
  local records="$base/state/records/items"
  obj="$(maint_obj)"; [[ "$obj" =~ ^O-[0-9]{4,8}$ ]] || return 0
  for f in $(grep -lx 'state: voting' "$base/state/records/suggestions/"S-*.txt 2>/dev/null); do
    sid="$(basename "$f" .txt)"; [[ "$sid" =~ ^S-[0-9]{4,8}$ ]] || continue
    n=0; open=no
    for i in $(grep -lE "^scope: vote-for:$sid:[0-9]+\$" "$records"/W-*.txt 2>/dev/null); do
      n=$((n + 1)); st="$(recovery_field "$i" state)"
      case "${st:-open}" in verified|withdrawn|deferred) ;; *) open=yes;; esac
    done
    [ "$open" = no ] && (( n < 30 )) || continue
    exco_as manager item "--objective=$obj" "--title=Vote on idea $sid" "--scope=vote-for:$sid:$((n + 1))" "--cost=10" \
      "--intent=Weigh idea $sid from one aspect no one has voted on yet and cast one vote with a reason that can be checked (owner 12-28: the AIs decide ideas by vote, also the owner's)." \
      "--accept=One vote line with a checkable reason, and the evidence of what was tried or looked at" >/dev/null || true
  done
  return 0
}
```

