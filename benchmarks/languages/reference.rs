// Rust port of the C references in benchmarks/{segmented-sieve,nqueens,matrix-product}.
// Same algorithms, same data layout, same output. Reference only.
//   reference bytes N SPAN | bits N WORDS | queens N | matrix N R SEED
use std::env;

fn isqrt64(n: u64) -> u64 {
    let mut x = 0u64;
    while (x + 1) * (x + 1) <= n { x += 1; }
    x
}

fn sieve(bytes: bool, n: u64, words: u64) -> u64 {
    if n < 2 { return 0; }
    let k = (n - 1) / 2;
    let r = isqrt64(n);
    let rk = if r >= 3 { (r - 1) / 2 } else { 0 };
    let mut c = vec![0u8; (rk + 1) as usize];
    let mut pr: Vec<u64> = Vec::new();
    let mut off: Vec<u64> = Vec::new();
    for i in 1..=rk {
        if c[i as usize] != 0 { continue; }
        let p = 2 * i + 1;
        let mut j = (p * p - 1) / 2;
        while j <= rk { c[j as usize] = 1; j += p; }
        pr.push(p); off.push((p * p - 1) / 2);
    }
    let mut count = 1u64;
    if bytes {
        let span = words;
        let mut f = vec![0u8; span as usize];
        let mut lo = 0u64;
        while lo <= k {
            let hi = if lo + span - 1 < k { lo + span - 1 } else { k };
            f.iter_mut().for_each(|x| *x = 0);
            for q in 0..pr.len() {
                let p = pr[q];
                let mut j = off[q];
                while j <= hi { f[(j - lo) as usize] = 1; j += p; }
                off[q] = j;
            }
            let marked: u64 = f.iter().map(|&x| x as u64).sum();
            count += hi - lo + 1 - marked - (lo == 0) as u64;
            lo += span;
        }
        return count;
    }
    let span = 64 * words;
    let mut w = vec![0u64; words as usize];
    let mut lo = 0u64;
    while lo <= k {
        let hi = if lo + span - 1 < k { lo + span - 1 } else { k };
        w.iter_mut().for_each(|x| *x = 0);
        if lo == 0 { w[0] = 1; }
        for q in 0..pr.len() {
            let p = pr[q];
            let mut j = off[q];
            while j <= hi { let b = j - lo; w[(b >> 6) as usize] |= 1u64 << (b & 63); j += p; }
            off[q] = j;
        }
        let bits = hi - lo + 1;
        let full = bits >> 6;
        for i in 0..full as usize { count += 64 - w[i].count_ones() as u64; }
        if bits & 63 != 0 {
            count += (bits & 63) - (w[full as usize] & ((1u64 << (bits & 63)) - 1)).count_ones() as u64;
        }
        lo += span;
    }
    count
}

struct S { mask: u64, topbit: u64, sidemask: u64, lastmask: u64, endbit: u64,
           bound1: usize, bound2: usize, sizee: usize, board: [u64; 64], c8: u64, c4: u64, c2: u64 }

fn check(s: &mut S) {
    let b = &s.board; let be = s.sizee;
    if b[s.bound2] == 1 {
        let mut ptn = 2u64; let mut own = 1usize;
        while own <= be {
            let mut bit = 1u64; let mut you = be;
            while b[you] != ptn && b[own] >= bit { bit <<= 1; you = you.wrapping_sub(1); }
            if b[own] > bit { return; }
            if b[own] < bit { break; }
            own += 1; ptn <<= 1;
        }
        if own > be { s.c2 += 1; return; }
    }
    if b[be] == s.endbit {
        let mut you = be - 1; let mut own = 1usize;
        while own <= be {
            let mut bit = 1u64; let mut ptn = s.topbit;
            while ptn != b[you] && b[own] >= bit { bit <<= 1; ptn >>= 1; }
            if b[own] > bit { return; }
            if b[own] < bit { break; }
            own += 1; you = you.wrapping_sub(1);
        }
        if own > be { s.c4 += 1; return; }
    }
    if b[s.bound1] == s.topbit {
        let mut ptn = s.topbit >> 1; let mut own = 1usize;
        while own <= be {
            let mut bit = 1u64; let mut you = 0usize;
            while b[you] != ptn && b[own] >= bit { bit <<= 1; you += 1; }
            if b[own] > bit { return; }
            if b[own] < bit { break; }
            own += 1; ptn >>= 1;
        }
    }
    s.c8 += 1;
}

fn bt2(s: &mut S, y: usize, l: u64, d: u64, r: u64) {
    let mut bm = s.mask & !(l | d | r);
    if y == s.sizee {
        if bm != 0 && bm & s.lastmask == 0 { s.board[y] = bm; check(s); }
        return;
    }
    if y < s.bound1 { bm &= !s.sidemask; }
    else if y == s.bound2 {
        if d & s.sidemask == 0 { return; }
        if d & s.sidemask != s.sidemask { bm &= s.sidemask; }
    }
    while bm != 0 {
        let bit = bm.wrapping_neg() & bm;
        s.board[y] = bit; bm ^= bit;
        bt2(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1);
    }
}

fn bt1(s: &mut S, y: usize, l: u64, d: u64, r: u64) {
    let mut bm = s.mask & !(l | d | r);
    if y == s.sizee { if bm != 0 { s.c8 += 1; } return; }
    if y < s.bound1 { bm &= !2u64; }
    while bm != 0 {
        let bit = bm.wrapping_neg() & bm;
        bm ^= bit;
        bt1(s, y + 1, (l | bit) << 1, d | bit, (r | bit) >> 1);
    }
}

fn sym_task(n: usize, t: usize) -> u64 {
    let mut s = S { mask: (1u64 << n) - 1, topbit: 1u64 << (n - 1), sidemask: 0, lastmask: 0, endbit: 0,
                    bound1: 0, bound2: 0, sizee: n - 1, board: [0; 64], c8: 0, c4: 0, c2: 0 };
    let first = t / n; let k = t % n;
    if first + 3 < n {
        s.bound1 = first + 2;
        let bit = 1u64 << s.bound1;
        s.board[0] = 1; s.board[1] = bit;
        let l = (2 | bit) << 1; let d = 1 | bit; let r = bit >> 1;
        let mut bm = s.mask & !(l | d | r);
        if 2 < s.bound1 { bm &= !2u64; }
        if n == 3 { return 0; }
        let mut i = 0; while i < k && bm != 0 { bm &= bm - 1; i += 1; }
        if bm == 0 { return 0; }
        let b = bm & bm.wrapping_neg();
        if 2 == s.sizee { s.c8 += 1; } else { bt1(&mut s, 3, (l | b) << 1, d | b, (r | b) >> 1); }
        return 8 * s.c8;
    }
    let b1 = first + 1 - (n - 3);
    s.sidemask = s.topbit | 1; s.lastmask = s.sidemask;
    s.endbit = s.topbit >> 1;
    for _ in 1..b1 { s.lastmask |= s.lastmask >> 1 | s.lastmask << 1; s.endbit >>= 1; }
    s.bound1 = b1;
    if n - 1 <= b1 { return 0; }
    s.bound2 = n - 1 - b1;
    if s.bound1 >= s.bound2 { return 0; }
    let bit = 1u64 << b1;
    s.board[0] = bit;
    let l = bit << 1; let d = bit; let r = bit >> 1;
    let mut bm = s.mask & !(l | d | r);
    if 1 == s.sizee { return 0; }
    if 1 < s.bound1 { bm &= !s.sidemask; }
    else if 1 == s.bound2 {
        if d & s.sidemask == 0 { return 0; }
        if d & s.sidemask != s.sidemask { bm &= s.sidemask; }
    }
    let mut i = 0; while i < k && bm != 0 { bm &= bm - 1; i += 1; }
    if bm == 0 { return 0; }
    let b = bm & bm.wrapping_neg();
    s.board[1] = b;
    bt2(&mut s, 2, (l | b) << 1, d | b, (r | b) >> 1);
    8 * s.c8 + 4 * s.c4 + 2 * s.c2
}

fn queens(n: usize) -> u64 {
    if n < 4 { return if n == 1 { 1 } else { 0 }; }
    let tasks = (n - 3 + (n - 1) / 2) * n;
    (0..tasks).map(|t| sym_task(n, t)).sum()
}

fn matrix(n: usize, r: usize, seed: i64) -> i64 {
    let mut u = vec![0i64; n * r]; let mut v = vec![0i64; n * r];
    let mut a = vec![0i64; n * n]; let mut bt = vec![0i64; n * n]; let mut out = vec![0i64; n * n];
    for i in 0..n * r { let x = i as i64; u[i] = (x * 7 + seed * 3) % 17 - 8; v[i] = (x * 11 + seed * 5) % 19 - 9; }
    for i in 0..n { for j in 0..n { bt[j * n + i] = (((i * n + j) as i64) * 13 + seed * 7) % 23 - 11; } }
    for i in 0..n { for j in 0..n {
        let mut s = 0i64; for t in 0..r { s += u[i * r + t] * v[j * r + t]; } a[i * n + j] = s; } }
    for i in 0..n { for j in 0..n {
        let mut s = 0i64; for k in 0..n { s += a[i * n + k] * bt[j * n + k]; } out[i * n + j] = s; } }
    let mut sum = 0i64;
    for i in 0..n * n { sum += out[i] * (1 + (i % 97) as i64); }
    sum
}

fn main() {
    let a: Vec<String> = env::args().collect();
    let x = |i: usize| a[i].parse::<u64>().unwrap();
    let out = match a[1].as_str() {
        "bytes" => sieve(true, x(2), x(3)).to_string(),
        "bits" => sieve(false, x(2), x(3)).to_string(),
        "queens" => queens(x(2) as usize).to_string(),
        "matrix" => matrix(x(2) as usize, x(3) as usize, x(4) as i64).to_string(),
        _ => std::process::exit(2),
    };
    println!("{}", out);
}
