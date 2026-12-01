# usage: run.sh host  -> best of 5 wall times per benchmark, and output check
for b in b1_small_add b2_text_out b3_even_big; do
  best=999; for i in 1 2 3 4 5; do s=$(date +%s.%N); $1 $b.axiom > /tmp/$b.out; e=$(date +%s.%N); t=$(echo "$e - $s" | bc); best=$(echo "if ($t < $best) $t else $best" | bc); done
  printf "%-14s %8.4f s   output %s\n" $b $best "$(head -c 40 /tmp/$b.out | tr -d '\n' | cut -c1-20)"
done
