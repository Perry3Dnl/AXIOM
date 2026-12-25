# EXONOMS on one page

EXONOMS is a small functional language. It has no `if`, `else`, `for`, `while`, `let`, `in`, `return`, `var`, classes, methods or assignment. Never write those words.

```
# a comment starts with #
Item = {id:Seq[N], n:N}                         # a record type
double(x:N) : N = x * 2                         # a function: name(parameter:Type) : Result = expression
```

**Several steps**: name a value with `name = value;` and end with the result. The separator is always `;`, never `,`. Inside another expression, put the steps in parentheses.
```
area(a:N, b:N) : N =
  w = a + 1;
  h = b + 1;
  w * h
```

**A choice** is always `test ? true -> A | false -> B`. A second choice goes in parentheses:
```
size(x:N) : Text = x < 10 ? true -> "small" | false -> (x < 100 ? true -> "middle" | false -> "big")
total = 1 + (x > 3 ? true -> x | false -> 0)     # parentheses inside a bigger expression
```

**Lists**: `[1, 2]`, `[]`, `xs ++ ys`, `len(xs)`, `xs[i]`, `slice(xs, from, to)` (without `to`), `0..5` (5 included; `0..-1` is empty).
```
[x * 2 | x <- xs, x > 3]                         # every x of xs that is greater than 3, doubled
[i | i <- 0..len(xs) - 1, xs[i] == 7]            # the places where xs has a 7
[b | x <- xss, b <- x ++ [32]]                   # joins lists of lists, a space (32) after each
len([1 | x <- xs, x == 7]) > 0                   # is there a 7 in xs?
```
In `[value | ...]` the parts after `|` are separated by `,`: first `x <- list`, then conditions.

**Going through a list with a memory**: `fold(start, xs, (s, x) -> next)`. With more than one value the memory is a record; an empty list in it needs its type.
```
fold(0, xs, (s, x) -> s + x)
fold({n: 0, best: 0}, xs, (s, x) -> {n: s.n + 1, best: (x > s.best ? true -> x | false -> s.best)}).best
fold({seen: ([] : Seq[N])}, xs, (s, x) -> {seen: s.seen ++ [x]}).seen
```
A record is always written in full: `{id: i.id, n: 5}`; there is no way to change one field.

**Numbers**: `N` is 0 and up, `I` also negative. `a - b` is an `I`. Where an `N` is needed, test first: `a >= b ? true -> a - b | false -> 0`. An index must be proven: `len(xs) < 1 ? true -> 0 | false -> xs[len(xs) - 1]`. Whole division `//`, remainder `%`.

**Text and bytes**: `Text` is `"abc"`; `Seq[N]` is bytes. `enc(Utf8, t)` makes bytes of a text, `enc(Dec, n)` makes the text of a number. `++` joins two of the same kind only.

**True and false**: `and`, `or`, `not x`, `==`, `!=`. Not `&&`, `||`, `!x`.

**Failures**: `f(x:N) : N !Small = need x > 3 !Small; x` fails when the test is false. Catch it: `f(2) ? !Small -> 0 | v -> v`.

**Recursion** must make a number smaller: `sumto(n:N) : N = n ? 0 -> 0 | m -> m + sumto(m - 1)`.

**Sorting**: `sort(x -> x.n, xs)` puts the lowest first and keeps equal ones in order.

A name you give inside a function may not be the name of another function.
