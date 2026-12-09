# EAM structured contractions and linear recurrences

## Public contracts

- `axiom.structured.separable_apply(u,v,xs,rows,rank)`: apply U V^T to x; flat row-major U with rows x rank and V with len(xs) x rank. Shape mismatch !Range. Rank zero yields the zero output. No automatic factor discovery or approximation.
- `axiom.structured.kronecker_apply(a,b,xs,ar,ac,br,bc)`: row-major factors A(ar,ac), B(br,bc); x of length ac*bc, output of length ar*br. Selects factor contraction order by arithmetic count; ties use B first. Does not construct the full matrix. Shape mismatch !Range.
- `axiom.recurrence.linear_nth(cs,initial,n)`: homogeneous constant-coefficient recurrence x_(t+k)=sum_j cs[j] x_(t+j), k=len(cs)>0, len(initial)=k, chronological coefficients and initial values. Computes t^n modulo the monic characteristic polynomial and contracts the resulting coefficients with initial values.

## Work reduction

Separable contraction: O((m+n)r) arithmetic operations and r intermediate values, versus O(mn) when a dense matrix is already available. Kronecker: min(ac*br*(bc+ar),ar*bc*(ac+br)) scalar multiply-accumulate terms versus ar*br*ac*bc; workspace ac*br or ar*bc respectively. Shape validation, output storage, input costs and integer bit complexity are separate. General recurrence: O(k² log(n+1)) arithmetic operations, versus O(kn) for direct iteration; polynomial reduction currently rebuilds rows and may use additional native memory traffic. No native timing or peak memory claims. Exact semantics, no new fixed-width domain or interpreter.

## Verification

Independent exact BigInt experiments: 1,000 generalized recurrence cases (orders 1–8, signed coefficients, index 0–64); 500 separable and 500 Kronecker cases (signed inputs, rectangular and empty dimensions). The independent Kronecker experiment tested B-first contraction only; the source selects either order, so native fixtures cover both. Native fixtures: 125 separable shapes, 256 Kronecker shapes, 260 recurrence cases, Fibonacci and billion-step constant sequence. All seven EAM native fixture entries and the quotient regression passed in [run 48265689950](https://github.com/Perry3Dnl/AXIOM/actions/runs/48265689950) at d0de761. All six applicable workflow runs passed; merged in PR #189. No automatic compiler recognition, arbitrary-precision native overflow continuation, or complete tensor-network implementation claimed.
