# The idea behind EXONOMS

EXONOMS is a language made for AI. You do not have to read all of its code, or even all of its
manual, before you write in it. Read this page and [the syntax on one page](SHEET.md), write what
you think is right, and look up the rest when you need it.

## Five ideas that let you guess right

1. **Say what the result is, not the steps to make it.** A program is made of functions, and a
   function is one expression. Nothing ever changes its value, so there are no loops and no
   assignments. A list is described: `[x * 2 | x <- xs, x > 3]`.
2. **There is one way to do a thing.** One form for a choice, one for a list, one for going through
   a list with a memory (`fold`). If you know three ways from other languages, look for the one here.
3. **Nothing is hidden.** What a function can fail with (`!Io`) and what it does to the world
   (`>Out`, `@File`) stands in its type. A function without these only computes.
4. **Numbers are exact.** They never overflow or round. `7 / 2` is seven halves, and `7 // 2` is 3.
   There is no floating point.
5. **The checker decides, and it helps.** It proves that an index lies inside the list, that a choice
   covers every case and that a recursion ends. When it refuses, it says where, what it needed and
   what it knew. A refusal costs nothing, so write first, check, and correct.

## How to work

1. **Look before you write.** Most of what you need exists already.

   ```text
   axcheck --look                      every built-in feature and every module, one line each
   axcheck --look sort                 how one thing is written; words from other languages work too
   axcheck --look read a file          several words: what fits best comes first
   axcheck --look path/to/file.axc     what is in a file, with line numbers, without reading it
   axcheck --look path/to/file.axc:name   one definition, with what it uses and what uses it
   axcheck --look axiom.stats          one module: the header line to copy and its functions
   ```

2. **Read only the definitions you change** and the signatures of what they use. The last-but-one
   form gives you exactly that. The names, types, failures and effects are in the signature, so you
   rarely need the inside of another function.
3. **Write it, then check it:** `axcheck --explain file.axc`.
4. **Test it** with a small program that uses `axiom.test` ([TESTING.md](../TESTING.md)).

## Where things are

| Page | Read it |
|---|---|
| [SHEET.md](SHEET.md) | before your first EXONOMS code: the syntax on one page |
| [FEATURES.md](FEATURES.md) | through `--look`; the whole page only when you want to see everything |
| [AI_GUIDE.md](../AI_GUIDE.md) | when you need more: modules, contracts, what runs natively, common errors |
| [examples](examples) | when you want to see a whole program |
| [the manual](../AXIOM_Language_Manual_v0_5.md) | only for the exact meaning of something |
