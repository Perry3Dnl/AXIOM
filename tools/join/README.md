# join

Joins two changes of one file without a model. Most changes that waited for main clashed on lists
(a test added to a workflow, a line in a README) or on other definitions of the same .axc file, not
on the same lines.

    join defs BASE OURS THEIRS OUT   an EXONOMS file, joined by whole top-level definitions
    join lines MERGED OUT            the output of git merge-file -p --diff3

`defs`: a definition changed on one side only takes that side; added on one side is added; removed
on one side and unchanged on the other is removed; changed differently on both sides is a clash.
A definition only THEIRS has goes after the nearest earlier one that OURS also has. A name that
comes again gets a number (name, name#2, ...); each `export` line is its own key.

`lines`: a block where both sides only added lines keeps ours, then theirs' new lines; where both
only removed lines, the lines both kept stay. Anything else stays a clash, so a removed line never
comes back.

Prints `joined` (OUT written) or `clash: ` and the definitions or blocks (OUT not written).
The test cases are in tests/: `join defs base.axc ours.axc theirs.axc OUT` gives want.axc, and
`join lines lines.txt OUT` gives `clash: block 2`.
