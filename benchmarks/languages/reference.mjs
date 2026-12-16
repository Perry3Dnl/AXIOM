// JavaScript (Node.js) port of the C references in benchmarks/{segmented-sieve,nqueens,matrix-product}.
// Same algorithms and output. JavaScript has no plain 64-bit integers, so the bit window
// uses twice as many 32-bit words (same 4 KiB window), queen boards are 32-bit integers
// (N <= 30), and matrix values are doubles, which hold every value here exactly (< 2^53).
//   node reference.mjs bytes N SPAN | bits N WORDS | queens N | matrix N R SEED
function isqrt(n) { let x = 0; while ((x + 1) * (x + 1) <= n) ++x; return x; }

function popcount32(x) {
  x = x - ((x >>> 1) & 0x55555555);
  x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
  return (Math.imul((x + (x >>> 4)) & 0x0f0f0f0f, 0x01010101) >>> 24);
}

function sieve(bytes, n, words) {
  if (n < 2) return 0;
  const k = Math.floor((n - 1) / 2), r = isqrt(n), rk = r >= 3 ? Math.floor((r - 1) / 2) : 0;
  const c = new Uint8Array(rk + 1), pr = new Float64Array(rk + 1), off = new Float64Array(rk + 1);
  let np = 0;
  for (let i = 1; i <= rk; ++i) {
    if (c[i]) continue;
    const p = 2 * i + 1;
    for (let j = (p * p - 1) / 2; j <= rk; j += p) c[j] = 1;
    pr[np] = p; off[np] = (p * p - 1) / 2; ++np;
  }
  let count = 1;
  if (bytes) {
    const span = words, f = new Uint8Array(span);
    for (let lo = 0; lo <= k; lo += span) {
      const hi = lo + span - 1 < k ? lo + span - 1 : k;
      f.fill(0);
      for (let q = 0; q < np; ++q) {
        const p = pr[q]; let j = off[q];
        for (; j <= hi; j += p) f[j - lo] = 1;
        off[q] = j;
      }
      let marked = 0;
      for (let i = 0; i < span; ++i) marked += f[i];
      count += hi - lo + 1 - marked - (lo === 0 ? 1 : 0);
    }
    return count;
  }
  const w32 = words * 2, span = 32 * w32, w = new Uint32Array(w32);
  for (let lo = 0; lo <= k; lo += span) {
    const hi = lo + span - 1 < k ? lo + span - 1 : k;
    w.fill(0);
    if (lo === 0) w[0] = 1;
    for (let q = 0; q < np; ++q) {
      const p = pr[q]; let j = off[q];
      for (; j <= hi; j += p) { const b = j - lo; w[b >>> 5] |= 1 << (b & 31); }
      off[q] = j;
    }
    const bits = hi - lo + 1, full = bits >>> 5;
    for (let i = 0; i < full; ++i) count += 32 - popcount32(w[i]);
    if (bits & 31) count += (bits & 31) - popcount32(w[full] & ((1 << (bits & 31)) - 1));
  }
  return count;
}

function symTask(n, t) {
  const B = new Int32Array(64);
  const sizee = n - 1, topbit = 1 << (n - 1), mask = (1 << n) - 1;
  let sidemask = 0, lastmask = 0, endbit = 0, bound1 = 0, bound2 = 0, c8 = 0, c4 = 0, c2 = 0;
  function check() {
    const be = sizee; let own, you, bit, ptn;
    if (B[bound2] === 1) {
      for (ptn = 2, own = 1; own <= be; own++, ptn <<= 1) {
        bit = 1;
        for (you = be; B[you] !== ptn && B[own] >= bit; you--) bit <<= 1;
        if (B[own] > bit) return;
        if (B[own] < bit) break;
      }
      if (own > be) { c2++; return; }
    }
    if (B[be] === endbit) {
      for (you = be - 1, own = 1; own <= be; own++, you--) {
        bit = 1;
        for (ptn = topbit; ptn !== B[you] && B[own] >= bit; ptn >>>= 1) bit <<= 1;
        if (B[own] > bit) return;
        if (B[own] < bit) break;
      }
      if (own > be) { c4++; return; }
    }
    if (B[bound1] === topbit) {
      for (ptn = topbit >>> 1, own = 1; own <= be; own++, ptn >>>= 1) {
        bit = 1;
        for (you = 0; B[you] !== ptn && B[own] >= bit; you++) bit <<= 1;
        if (B[own] > bit) return;
        if (B[own] < bit) break;
      }
    }
    c8++;
  }
  function bt2(y, l, d, r) {
    let bm = mask & ~(l | d | r), bit;
    if (y === sizee) {
      if (bm && !(bm & lastmask)) { B[y] = bm; check(); }
      return;
    }
    if (y < bound1) bm &= ~sidemask;
    else if (y === bound2) {
      if (!(d & sidemask)) return;
      if ((d & sidemask) !== sidemask) bm &= sidemask;
    }
    while (bm) {
      bm ^= B[y] = bit = -bm & bm;
      bt2(y + 1, (l | bit) << 1, d | bit, (r | bit) >>> 1);
    }
  }
  function bt1(y, l, d, r) {
    let bm = mask & ~(l | d | r), bit;
    if (y === sizee) { if (bm) c8++; return; }
    if (y < bound1) bm &= ~2;
    while (bm) {
      bm ^= bit = -bm & bm;
      bt1(y + 1, (l | bit) << 1, d | bit, (r | bit) >>> 1);
    }
  }
  const first = Math.floor(t / n), k = t % n;
  if (first < n - 3) {
    bound1 = first + 2;
    const bit = 1 << bound1;
    B[0] = 1; B[1] = bit;
    const l = (2 | bit) << 1, d = 1 | bit, r = bit >>> 1;
    let bm = mask & ~(l | d | r);
    if (2 < bound1) bm &= ~2;
    if (n === 3) return 0;
    for (let i = 0; i < k && bm; i++) bm &= bm - 1;
    if (!bm) return 0;
    const b = bm & -bm;
    if (2 === sizee) c8++; else bt1(3, (l | b) << 1, d | b, (r | b) >>> 1);
    return 8 * c8;
  }
  const b1 = first - (n - 3) + 1;
  sidemask = lastmask = topbit | 1;
  endbit = topbit >>> 1;
  for (let i = 1; i < b1; i++) { lastmask |= lastmask >>> 1 | lastmask << 1; endbit >>>= 1; }
  bound1 = b1; bound2 = n - 1 - b1;
  if (bound1 >= bound2) return 0;
  const bit = 1 << b1;
  B[0] = bit;
  const l = bit << 1, d = bit, r = bit >>> 1;
  let bm = mask & ~(l | d | r);
  if (1 === sizee) return 0;
  if (1 < bound1) bm &= ~sidemask;
  else if (1 === bound2) {
    if (!(d & sidemask)) return 0;
    if ((d & sidemask) !== sidemask) bm &= sidemask;
  }
  for (let i = 0; i < k && bm; i++) bm &= bm - 1;
  if (!bm) return 0;
  const b = bm & -bm;
  B[1] = b;
  bt2(2, (l | b) << 1, d | b, (r | b) >>> 1);
  return 8 * c8 + 4 * c4 + 2 * c2;
}

function queens(n) {
  if (n < 4) return n === 1 ? 1 : 0;
  let total = 0;
  for (let t = 0; t < (n - 3 + Math.floor((n - 1) / 2)) * n; t++) total += symTask(n, t);
  return total;
}

function matrix(n, r, seed) {
  const u = new Float64Array(n * r), v = new Float64Array(n * r);
  const a = new Float64Array(n * n), bt = new Float64Array(n * n), out = new Float64Array(n * n);
  for (let i = 0; i < n * r; i++) { u[i] = (i * 7 + seed * 3) % 17 - 8; v[i] = (i * 11 + seed * 5) % 19 - 9; }
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) bt[j * n + i] = ((i * n + j) * 13 + seed * 7) % 23 - 11;
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
    let s = 0; for (let t = 0; t < r; t++) s += u[i * r + t] * v[j * r + t]; a[i * n + j] = s;
  }
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
    let s = 0; for (let k = 0; k < n; k++) s += a[i * n + k] * bt[j * n + k]; out[i * n + j] = s;
  }
  let sum = 0;
  for (let i = 0; i < n * n; i++) sum += out[i] * (1 + i % 97);
  return sum;
}

const [mode, ...rest] = process.argv.slice(2);
const x = rest.map(Number);
const result = mode === 'bytes' ? sieve(true, x[0], x[1]) : mode === 'bits' ? sieve(false, x[0], x[1])
  : mode === 'queens' ? queens(x[0]) : mode === 'matrix' ? matrix(x[0], x[1], x[2]) : process.exit(2);
console.log(String(result));
