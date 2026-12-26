# EXONOMS on one page

EXONOMS is a small functional language. It has no `if`, `then`, `else`, `for`, `while`, `let`, `in`, `where`, `case`, `return`, `var`, classes, methods or assignment. Never write those words. Write little: most tasks are one list expression or one `fold`. Use the functions the program already has; make few helpers.

```
# a comment starts with #
Item = {id:Seq[N], n:N}                         # a record type
double(x:N) : N = x * 2                         # a function: name(parameter:Type) : Result = expression
isbig(x:N) : B = x > 100                        # a test gives B, true or false
```

A function starts at the beginning of a line. Never put a function inside another function; put helpers above it.

**Types** are only: `N` (0, 1, 2, ...), `I` (also negative), `B` (true or false; there is no `Bool`), `Text`, `Seq[N]` (a list of numbers, also used for bytes), `Seq[Seq[N]]`, and records. A parameter cannot be a function.

**Several steps**: name a value with `name = value;` and end with the result. The separator is always `;`, never `,`.
```
area(a:N, b:N) : N =
  w = a + 1;
  h = b + 1;
  w * h
```

**A choice** is always `test ? true -> A | false -> B`, where test is a `B`. Steps, or a second choice, inside A or B go in parentheses. A choice inside a bigger expression goes in parentheses too.
```
size(x:N) : Text = x < 10 ? true -> "small" | false -> (x < 100 ? true -> "middle" | false -> "big")
grow(x:N) : N = x > 3 ? true -> (y = x + 1; y * y) | false -> 0
total(x:N) : N = 1 + (x > 3 ? true -> x | false -> 0)
```

**Lists**: `[1, 2]`, `[]`, `xs ++ ys`, `len(xs)`, `xs[i]`, `slice(xs, from, to)` (without `to`), `0..5` (5 included; `0..-1` is empty).
```
[x * 2 | x <- xs, x > 3]                         # every x of xs that is greater than 3, doubled (map and filter)
[i | i <- 0..len(xs) - 1, xs[i] == 7]            # the places where xs has a 7
[b | x <- xss, b <- x ++ [32]]                   # joins lists of lists, a space (32) after each
[xs[i] | i <- 0..len(xs) - 1, i > 0]             # xs without the first; slice(xs, 1, len(xs)) does the same
len([1 | x <- xs, x == 7]) > 0                   # is there a 7 in xs?
len([1 | x <- xs, x > 7])                        # how many are greater than 7?
fold(0, xs, (m, x) -> (x > m ? true -> x | false -> m))   # the greatest
```
In `[value | ...]` the parts after `|` are separated by `,`: first `x <- list`, then conditions. There is no `max`, `min`, `map`, `filter`, `reverse`, `contains`, `find` or `foldl`, and no `xs.name(...)`: write them as above.

**Going through a list with a memory**: `fold(start, xs, (s, x) -> next)`. With more than one value the memory is a record; an empty list in it needs its type.
```
fold({n: 0, best: 0}, xs, (s, x) -> {n: s.n + 1, best: (x > s.best ? true -> x | false -> s.best)}).best
fold({seen: ([] : Seq[N])}, xs, (s, x) -> {seen: s.seen ++ [x]}).seen
```
A record is always written in full: `{id: i.id, n: 5}`; there is no way to change one field.

**Numbers**: `a - b` and `-1` are an `I`. Where an `N` is needed, test first: `a >= b ? true -> a - b | false -> 0`. For "not found" use an empty list, not -1. The last of a list: `len(xs) < 1 ? true -> 0 | false -> xs[len(xs) - 1]` (write `len(xs) < 1`, not `len(xs) == 0`). Whole division `//`, remainder `%`.

**Text and bytes**: `"abc"` is a `Text`, not a `Seq[N]`. `enc(Utf8, "abc")` makes bytes of it, `enc(Dec, n)` makes the text of a number. `++` and `==` take two of the same kind only.

**True and false**: `and`, `or`, `not x`, `==`, `!=`. Not `&&`, `||`, `!x`.

**Failures**: `f(x:N) : N !Small = need x > 3 !Small; x` fails when the test is false. Catch it: `f(2) ? !Small -> 0 | v -> v`.

**Recursion** must make a number smaller: `sumto(n:N) : N = n ? 0 -> 0 | m -> m + sumto(m - 1)`.

**Sorting**: `sort(x -> x.n, xs)` puts the lowest first and keeps equal ones in order.

A name you give inside a function may not be the name of another function.

## Two solved tasks

Task: Write `late`: the names of the jobs that took longer than max minutes, each followed by a line end (byte 10). A job without a name shows "no name".
```
nameof(j:Job) : Seq[N] = len(j.name) == 0 ? true -> tb("no name") | false -> j.name
late(jobs:Seq[Job], max:N) : Seq[N] = [b | j <- jobs, j.minutes > max, b <- nameof(j) ++ [10]]
```

Task: Change `report`. It must give the number of jobs, the longest time, and the text "all done" when no job is open.
Now:
```
report(jobs:Seq[Job]) : Report = {count: len(jobs), longest: 0, says: []}
```
Answer:
```
report(jobs:Seq[Job]) : Report =
  open = [j | j <- jobs, j.state != tb("done")];
  longest = fold(0, jobs, (m, j) -> (j.minutes > m ? true -> j.minutes | false -> m));
  {count: len(jobs), longest: longest, says: (len(open) == 0 ? true -> tb("all done") | false -> [])}
```
