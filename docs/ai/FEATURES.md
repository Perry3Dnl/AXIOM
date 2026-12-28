# Everything that is built in

One entry for every feature of the language. Look one up with `axcheck --look WORD`: the word may be
its name here or its name in another language. In an entry, `also` lists those other names, `gives`
shows an example with its result, and `write` shows a form. The test
`compiler/tests/native/lookup_test.axc` runs every example, checks every form and refuses a built-in
function that has no entry, so this page cannot fall behind the language.

## The shape of a program

### function
A name, its parameters with their types, and one expression. It starts at the beginning of a line; a function never stands inside another. The result type is optional, and is checked when you give it.
- also: def, func, fn, procedure, method, lambda, declare
- write: `double(x:N) : N = x * 2`

### value
Gives a name to a value for the lines after it. Steps are separated by `;` and the last one is the result. A name keeps its value for good.
- also: let, var, const, variable, assign, assignment, where, binding, block, return
- gives: `(a = 2; b = a + 1; a * b)` is `6`

### function value
A small function without a name, given to `fold`, `sort`, `until` and the others.
- also: lambda, arrow, closure, anonymous, callback
- gives: `sort(p -> p.n, [{n: 2}, {n: 1}])` is `[{n: 1}, {n: 2}]`

### comment
From `#` to the end of the line. Put it above a function: `--look` shows it.
- also: remark, documentation, docstring

### main
What the program does when it runs. Every program has one; a module has none.
- also: start, entry, run, program
- write: `main = >Out "hello\n"`

### module
A file whose `export` functions other files use. The header line stands at the top, with the hash of the module; `axcheck --look axiom.text` prints the line to copy.
- also: import, include, require, use, package, library, export, namespace, header, pin, hash

## Types

### N, I, Q, U8
Whole numbers from 0 (`N`), whole numbers (`I`), exact fractions (`Q`) and bytes 0 to 255 (`U8`). None has a largest value, except the byte. `N` fits where `I` is asked, and `I` where `Q` is.
- also: int, integer, number, natural, nat, float, double, decimal, long, byte, unsigned, rational, fraction, bigint
- gives: `1 / 2 + 1 / 3` is `5 / 6`

### B
`true` or `false`. Only a test gives one; a number is not a test.
- also: bool, boolean, true, false

### Text, Ch
`"abc"` is a `Text`, `'a'` is one character. A `Text` is a list of characters, so `len`, `slice`, `++` and `[... | c <- t]` work on it.
- also: string, str, char, character, quote
- gives: `len("abc")` is `3`

### Seq
A list. `Seq[N]` is a list of numbers, `Seq[Seq[N]]` a list of lists. An empty list may need its type.
- also: list, array, vector, slice, collection, tuple, empty
- gives: `[1, 2] ++ ([] : Seq[N])` is `[1, 2]`

### record
Named fields. A record is always written in full; there is no way to change one field. `Name = {...}` gives a record type a name.
- also: struct, object, class, dict, dictionary, field, type, dataclass, tuple, property, map
- gives: `(p = {x: 1, y: 2}; p.x + p.y)` is `3`

## Choices and tests

### choice
Test, then what to give in each case. Every case must be covered. A choice inside a bigger expression, or steps after `->`, go in parentheses.
- also: if, else, then, elif, ternary, switch, case, match, when, condition, branch, cond
- gives: `(3 > 2 ? true -> "yes" | false -> "no")` is `"yes"`
- gives: `(7 ? 0 -> "none" | 7 -> "seven" | _ -> "other")` is `"seven"`

### and, or, not
Join tests. `or` and `and` stop as soon as the answer is known.
- also: &&, ||, !, negate
- gives: `(1 < 2 and not (2 < 1))` is `true`

### ==, !=, <, <=, >, >=
Compare two values of the same kind. `==` works on lists, texts and records too.
- also: equals, equal, compare, comparison, less, greater, same, different, unequal
- gives: `([1, 2] == [1, 2])` is `true`

## Numbers

### +, -, *
Exact. `N - N` is an `I`, because it can be below zero.
- also: add, plus, subtract, minus, multiply, times, arithmetic, overflow
- gives: `2 - 5` is `-3`

### /, //, %
`/` gives the exact fraction, `//` the whole part and `%` the remainder, which is never negative. All fail with `!Div0` on zero, unless the checker knows it is not zero.
- also: divide, division, div, mod, modulo, remainder, floor, round, quotient
- gives: `-7 // 2` is `-4`
- gives: `-7 % 3` is `2`

### greatest, smallest of two
There is no `max` or `min`; write the choice.
- also: max, min, maximum, minimum, clamp
- gives: `(a = 3; b = 5; a > b ? true -> a | false -> b)` is `5`

### absolute value
There is no `abs`; write the choice.
- also: abs, sign, negative
- gives: `(a = 0 - 3; a < 0 ? true -> 0 - a | false -> a)` is `3`

### as
Makes a value fit a smaller type, and fails with `!Range` when it does not. `e : N` only asks the checker to prove it.
- also: cast, convert, conversion, narrow, int, parseint
- gives: `(5 as N)` is `5`

### even
True for an even number; `not even(n)` for an odd one.
- also: odd, parity
- gives: `even(10)` is `true`

### isqrt
The whole part of the square root.
- also: sqrt, root, square
- gives: `isqrt(17)` is `4`

### powmod
`powmod(b, e, m)` is b to the power e, modulo m.
- also: pow, power, exponent, modpow
- gives: `powmod(2, 10, 1000)` is `24`

### power
There is no operator for a power; multiply along a list.
- also: pow, exponent, **, ^
- gives: `fold(1, 1..5, (p, i) -> p * 2)` is `32`

### band, bor, xor
Bitwise and, or, exclusive or.
- also: bitwise, bits, &, |, ^, mask
- gives: `[band(12, 10), bor(12, 10), xor(12, 10)]` is `[8, 14, 6]`

### shl, shr
Move the bits left or right: times or divided by a power of two.
- also: shift, <<, >>, bits
- gives: `[shl(3, 2), shr(12, 2)]` is `[12, 3]`

### bitlen
How many binary digits a number has.
- also: log2, log, bits, width
- gives: `bitlen(8)` is `4`

### random
`@Rnd[n]` gives n random bytes. Two readings are never the same.
- also: rand, rnd, dice, entropy, uuid
- write: `dice() = @Rnd[4]`

### sample, shuffle
`sample(xs, n)` picks n elements at random, `shuffle(xs)` puts a list in random order.
- also: random, choose, pick, choice
- write: `pick() = sample([1, 2, 3], 2)`
- write: `mixed() = shuffle([1, 2, 3])`

## Lists

### list from a list
`[value | x <- xs, test]`: for every x of xs that passes the test, the value. More than one `<-` goes through every pair.
- also: for, foreach, loop, map, filter, comprehension, select, flatmap, flatten, each, iterate, where, in
- gives: `[x * 2 | x <- [1, 5, 9], x > 3]` is `[10, 18]`
- gives: `[b | x <- [[1], [2, 3]], b <- x]` is `[1, 2, 3]`

### a..b
The whole numbers from a to b, b included. `by` sets the step. `0..-1` is empty.
- also: range, count, sequence, step, by, for
- gives: `[i | i <- 0..10 by 5]` is `[0, 5, 10]`

### len
How many elements a list, or characters a text, has.
- also: length, size, count, empty
- gives: `len([4, 5, 6])` is `3`

### xs[i]
The element at place i, from 0. Fails with `!Oob` outside the list, unless the checker knows that i is inside.
- also: index, get, at, nth, first, last, head, element, lookup, oob
- gives: `(xs = [4, 5, 6]; len(xs) < 1 ? true -> 0 | false -> xs[len(xs) - 1])` is `6`

### slice
`slice(xs, a, b)`: the elements from place a up to, but not including, b. Never fails. Works on text too.
- also: sublist, substring, substr, take, drop, tail, rest, part, cut
- gives: `slice([1, 2, 3, 4], 1, 3)` is `[2, 3]`

### ++
Puts two lists, or two texts, after each other.
- also: append, concat, concatenate, join, push, extend, add, prepend
- gives: `"ab" ++ "cd"` is `"abcd"`

### contains
Is a value in the list? Count where it is.
- also: in, includes, has, member, elem, any, exists, find, search, all, every
- gives: `len([1 | x <- [4, 7], x == 7]) > 0` is `true`

### indexof
The places where a list has a value; an empty list means not found.
- also: find, position, search, findindex, where, index
- gives: `[i | i <- 0..2, [4, 7, 4][i] == 4]` is `[0, 2]`

### reverse
Take the places from the last to the first.
- also: reversed, backwards
- gives: `(xs = [1, 2, 3]; [xs[len(xs) - 1 - i] | i <- 0..len(xs) - 1])` is `[3, 2, 1]`

### zip, enumerate
Go through the places and take from both lists.
- also: pair, pairs, combine, parallel, index, together
- gives: `(a = [1, 2]; b = [5, 6]; [a[i] * b[i] | i <- 0..len(a) - 1, i < len(b)])` is `[5, 12]`

### sum, mean
The total of a list, and its exact average. `mean` of an empty list fails with `!Empty`.
- also: total, average, add, reduce
- gives: `sum([1, 2, 3])` is `6`

### sort
`sort(x -> key, xs)`: lowest key first; equal ones keep their order.
- also: order, orderby, sorted, rank, sortby, descending
- gives: `sort(x -> 0 - x, [1, 3, 2])` is `[3, 2, 1]`

### fold
`fold(start, xs, (s, x) -> next)`: goes through a list with a memory and gives the last memory. More than one value: make the memory a record.
- also: reduce, foldl, foldr, accumulate, aggregate, loop, for, accumulator, max, min, inject
- gives: `fold(0, [3, 9, 4], (m, x) -> (x > m ? true -> x | false -> m))` is `9`

### scan
As `fold`, but gives every memory on the way, with the start. For running totals and tables.
- also: cumulative, prefix, running, accumulate, partial
- gives: `scan(0, [1, 2, 3], (s, x) -> s + x)` is `[0, 1, 3, 6]`

### until
`until(stop, step, start, most)`: repeats a step until the test is true. Fails with `!Bound` after `most` steps.
- also: while, loop, repeat, do, iterate, recursion, forever, break
- gives: `until(n -> n > 100, n -> n * 2, 1, 50)` is `128`

### grow
`grow(stop, next, start, most)`: builds a list in which a new element may use all earlier ones. Fails with `!Bound` after `most` steps.
- also: dynamic, memo, generate, while, fibonacci, dp, unfold
- gives: `grow(xs -> len(xs) == 6, xs -> (len(xs) < 2 ? true -> 1 | false -> xs[len(xs) - 1] + xs[len(xs) - 2]), [1, 1], 10)` is `[1, 1, 2, 3, 5, 8]`

### scatter
`scatter(table, xs, (t, x) -> places, (old, x) -> new)`: for every x, changes these places of the table. For counting and sieves, without copying the table.
- also: histogram, tally, sieve, bucket, group, groupby, table, update, counter
- gives: `scatter([0, 0, 0], [2, 0, 2], (t, x) -> [x], (old, x) -> old + 1)` is `[1, 0, 2]`

### amend
`amend(table, memory, xs, (t, s, x) -> {s: memory, w: [{i: place, v: value}]})`: a `fold` that also owns a table and says what to write in it.
- also: mutate, update, set, inplace, unionfind, state, table, write
- gives: `amend([0, 0], 5, [1], (t, s, x) -> {s: s + 1, w: [{i: x, v: s}]}).t` is `[0, 5]`

### settle
`settle(table, start, (t, key, place) -> offers, most)`: a queue that takes the lowest key first. For shortest paths.
- also: dijkstra, shortest, path, priority, queue, heap, graph, bfs, astar
- gives: `settle([99, 99], [{k: 0, i: 0}], (t, k, i) -> [{k: k + 7, i: 1}], 5)` is `[0, 7]`

### recursion
A function may call itself when a whole number gets smaller each time, and the checker can see it. Often `fold` or `until` is simpler.
- also: recursive, self, base, induction, terminate
- write: `sumto(n:N) : N = n ? 0 -> 0 | m -> m + sumto(m - 1)`

## Text and bytes

### enc
`enc(Dec, n)` writes a number as text, `enc(BoolText, b)` a true or false, `enc(Utf8, t)` turns a text into bytes, `enc(Hex2, b)` a byte into two hex digits.
- also: tostring, str, format, encode, stringify, print, bytes, hex, utf8, itoa, interpolate, interpolation, number
- gives: `enc(Dec, 42) ++ " " ++ enc(BoolText, true)` is `"42 true"`

### dec
The way back: `dec(Dec, t)` reads a whole number, `dec(Utf8, bytes)` makes a text of bytes. Fails with `!Parse` when it cannot.
- also: parse, parseint, atoi, decode, int, tonumber, read, frombytes, utf8
- gives: `(dec(Dec, "x1") ? !Parse -> 0 | n -> n)` is `0`
- gives: `(dec(Utf8, [(b as U8) | b <- [104, 105]]) ? !_ -> "" | t -> t)` is `"hi"`

### Json
`enc(Json, value)` writes any value as JSON, `dec(Json[T], text)` reads JSON into the type T and skips the fields T does not have.
- also: json, serialize, deserialize, stringify, api
- write: `age(t:Text) = dec(Json[{age:N}], t).age`

### split, join
`split(t, c)` cuts a text at every character c, `join(ts, between)` puts texts together.
- also: lines, words, explode, implode, csv, separator, concat
- gives: `split("a,b,c", ',')` is `["a", "b", "c"]`
- gives: `join(["a", "b"], "-")` is `"a-b"`

### replace in a text
Go through the characters and give another one.
- also: replace, substitute, upper, lower, uppercase, lowercase, translate, regex, trim, strip
- gives: `[(c == 'a' ? true -> 'o' | false -> c) | c <- "banana"]` is `"bonono"`

## Failures

### need
`need test !Name;` goes on only when the test is true, and otherwise fails with that name. After it the checker knows that the test is true.
- also: assert, require, throw, raise, error, exception, guard, panic, precondition, check, validate
- write: `half(n:N) : N !Odd = need even(n) !Odd; n // 2`

### ? !Name ->
Catches a failure, as the first cases of a choice. `!_` catches every failure. What is not caught goes on to the caller, and ends the program when nobody catches it.
- also: try, catch, except, rescue, handle, finally, error, exception, recover, result, option, null, none, maybe
- gives: `([1, 2][(5 as N)] ? !Oob -> 0 | v -> v)` is `0`

### names of failures
Built in: `!Div0` `!Oob` (outside a list) `!Parse` `!Range` `!Empty` `!Bound` (too many steps) `!Deny` (not allowed) `!Io` `!Budget`. You can give your own name, with a capital.
- also: errors, div0, oob, parse, range, bound, deny, io, exit

### : R !F @E
The full type of a function: its result, then every failure, then every effect. An `export` function must have it; for others it is found by itself.
- also: signature, contract, annotation, effect, effects, throws, type, declare
- write: `load(p:Text) : Text !Io !Deny !Parse @File = @File[p]`

## The world outside

### >Out
Writes text or bytes to the output. It adds no line end; write `"\n"` yourself.
- also: print, println, echo, output, write, log, console, stdout, printf, puts
- write: `hello() = >Out "n = " ++ enc(Dec, 5) ++ "\n"`

### @In.line, @In.secret
Reads one line that the user types; `@In.secret` does not show the typing. Fails with `!Empty` when there is no more input.
- also: input, stdin, readline, prompt, ask, password, scanf, keyboard, in, secret
- write: `ask() = (>Out "name? "; @In.line)`

### @File, @Bytes
`@File[path]` reads a whole file as text, `@Bytes[path]` as bytes.
- also: read, open, load, readfile, file, binary
- write: `text(p:Text) = @File[p]`
- write: `size(p:Text) = len(@Bytes[p])`

### >File
Writes a whole file, from text or bytes. The old file stays until the new one is complete.
- also: write, save, writefile, store, create, file
- write: `save(p:Text, t:Text) = >File[p] t`

### @Dir
The names in a folder, sorted; the name of a folder ends in `/`.
- also: ls, listdir, readdir, directory, folder, glob, files, walk
- write: `names(p:Text) = @Dir[p]`

### make_dir, remove_file, remove_dir, rename
Make a folder, remove a file or an empty folder, give a file another name or place.
- also: mkdir, delete, rm, unlink, rmdir, move, mv, folder, directory, file
- write: `tidy() = (make_dir("a"); rename("b", "a/b"); remove_file("a/b"); remove_dir("a"))`

### run_process
`run_process(path, args, input)` starts another program and waits for it. Gives `{exit, out, err}`.
- also: exec, spawn, system, shell, subprocess, command, popen
- write: `today() = run_process("/usr/bin/env", ["date"], "").out`

### run_program
`run_program(path, input, steps, cells)` runs a program made by the old compiler under limits. Native programs use `run_process`.
- also: sandbox, embed, eval
- write: `old() = run_program("a.axiom", "", 1000, 1000).status`

### program_args
The words after the program's name on the command line.
- also: argv, args, arguments, commandline, flags, options, sys
- write: `first() = (a = program_args(); len(a) < 1 ? true -> "" | false -> a[0])`

### offers
Asks whether something from outside, such as `"Out"` or `"Net"`, is there now. Not in native programs yet.
- also: available, supports, permission, capability, env
- write: `online() = offers("Net")`

### http, dhmp_request
`http(method, url, headers, body)` sends one request and gives `{status, headers, body}`. `dhmp_request` is the same under its own name. Not in native programs yet.
- also: fetch, get, post, request, url, web, download, curl, internet, network, api
- write: `page() = http("GET", "https://exonoms.com/", [], "").body`

### dhmp_open, dhmp_connect, dhmp_send, dhmp_recv, dhmp_close, dhmp_serve, dhmp_answer
A connection that stays open, and answering requests of others. See docs/DHMP_MESSAGES.md. Not in native programs yet.
- also: socket, tcp, udp, server, listen, connect, stream, websocket, network, serve
- write: `line() = dhmp_connect("host:99", 1000)`

### net_send, net_recv
Messages inside one computer. See docs/Network_Loopback.md. Not in native programs yet.
- also: loopback, socket, ipc, network
- write: `tell() = net_send(9000, "hi")`

### mbox_open, mbox_send, mbox_recv
A mailbox at a relay, for programs that cannot reach each other. See docs/DHMP_RELAY.md. Not in native programs yet.
- also: mailbox, queue, relay, message, network
- write: `take(m:N) = mbox_recv(m)`

### clock
The time comes from the module `axiom.clock`; a phone app and a game get it from their host.
- also: time, now, date, sleep, timer, milliseconds, datetime

### screen, sound, touch, sensors
In modules, not in the language: `axiom.frame`, `axiom.device`, `axiom.app_state`, and `axiom.game` for games. The user interface has its own language, see ui/README.md.
- also: ui, gui, window, draw, pixel, graphics, audio, game, android, gps, button, frame, canvas

## Limits and tests

### budget, cost
`budget({steps: n}, () -> e)` stops e with `!Budget` when it takes more steps (or `cells` of memory, or `ms`). `cost(() -> e)` gives `{value, steps, cells}`.
- also: timeout, limit, profile, benchmark, measure, memory, deadline
- gives: `(budget({steps: 5}, () -> sum([1, 2, 3, 4, 5, 6])) ? !Budget -> 0 | v -> v)` is `0`

### test
A program that uses `axiom.test`: `t.report("name", [t.eq_int("adds", 1 + 2, 3)])`. Run it with `axiom-test file_test.axc`.
- also: unittest, assert, check, expect, testing, spec

## Not in EXONOMS

### class
There are no classes, objects or methods. Use a record and functions that take it.
- also: object, method, interface, inheritance, extends, new, this, self, constructor, trait

### changing a value
There is none. Make a new value, or let `fold` carry it along.
- also: mutable, mutate, increment, +=, ++i, set, state, global, static

### thread
There are no threads or `async`. The compiler can move a loop whose items are independent to the graphics card by itself (core/gpu/README.md).
- also: async, await, parallel, concurrency, promise, lock, mutex, gpu, coroutine
