Two solved tasks, to show how EXONOMS code looks.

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
