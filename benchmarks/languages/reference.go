// Go port of the C references in benchmarks/{segmented-sieve,nqueens,matrix-product}.
// Same algorithms, same data layout, same output. Reference only.
//   reference bytes N SPAN | bits N WORDS | queens N | matrix N R SEED
package main

import (
	"fmt"
	"math/bits"
	"os"
	"strconv"
)

func isqrt64(n uint64) uint64 {
	x := uint64(0)
	for (x+1)*(x+1) <= n {
		x++
	}
	return x
}

func sieve(useBytes bool, n, words uint64) uint64 {
	if n < 2 {
		return 0
	}
	k := (n - 1) / 2
	r := isqrt64(n)
	rk := uint64(0)
	if r >= 3 {
		rk = (r - 1) / 2
	}
	c := make([]byte, rk+1)
	var pr, off []uint64
	for i := uint64(1); i <= rk; i++ {
		if c[i] != 0 {
			continue
		}
		p := 2*i + 1
		for j := (p*p - 1) / 2; j <= rk; j += p {
			c[j] = 1
		}
		pr = append(pr, p)
		off = append(off, (p*p-1)/2)
	}
	count := uint64(1)
	if useBytes {
		span := words
		f := make([]byte, span)
		for lo := uint64(0); lo <= k; lo += span {
			hi := k
			if lo+span-1 < k {
				hi = lo + span - 1
			}
			clear(f)
			for q := range pr {
				p, j := pr[q], off[q]
				for ; j <= hi; j += p {
					f[j-lo] = 1
				}
				off[q] = j
			}
			marked := uint64(0)
			for _, x := range f {
				marked += uint64(x)
			}
			first := uint64(0)
			if lo == 0 {
				first = 1
			}
			count += hi - lo + 1 - marked - first
		}
		return count
	}
	span := 64 * words
	w := make([]uint64, words)
	for lo := uint64(0); lo <= k; lo += span {
		hi := k
		if lo+span-1 < k {
			hi = lo + span - 1
		}
		clear(w)
		if lo == 0 {
			w[0] = 1
		}
		for q := range pr {
			p, j := pr[q], off[q]
			for ; j <= hi; j += p {
				b := j - lo
				w[b>>6] |= 1 << (b & 63)
			}
			off[q] = j
		}
		nb := hi - lo + 1
		full := nb >> 6
		for i := uint64(0); i < full; i++ {
			count += 64 - uint64(bits.OnesCount64(w[i]))
		}
		if nb&63 != 0 {
			count += (nb & 63) - uint64(bits.OnesCount64(w[full]&((1<<(nb&63))-1)))
		}
	}
	return count
}

type S struct {
	mask, topbit, sidemask, lastmask, endbit uint64
	bound1, bound2, sizee                    int
	board                                    [64]uint64
	c8, c4, c2                               uint64
}

func check(s *S) {
	B := &s.board
	be := s.sizee
	if B[s.bound2] == 1 {
		own, ptn := 1, uint64(2)
		for ; own <= be; own, ptn = own+1, ptn<<1 {
			bit := uint64(1)
			for you := be; B[you] != ptn && B[own] >= bit; you-- {
				bit <<= 1
			}
			if B[own] > bit {
				return
			}
			if B[own] < bit {
				break
			}
		}
		if own > be {
			s.c2++
			return
		}
	}
	if B[be] == s.endbit {
		own, you := 1, be-1
		for ; own <= be; own, you = own+1, you-1 {
			bit := uint64(1)
			for ptn := s.topbit; ptn != B[you] && B[own] >= bit; ptn >>= 1 {
				bit <<= 1
			}
			if B[own] > bit {
				return
			}
			if B[own] < bit {
				break
			}
		}
		if own > be {
			s.c4++
			return
		}
	}
	if B[s.bound1] == s.topbit {
		ptn := s.topbit >> 1
		for own := 1; own <= be; own, ptn = own+1, ptn>>1 {
			bit := uint64(1)
			for you := 0; B[you] != ptn && B[own] >= bit; you++ {
				bit <<= 1
			}
			if B[own] > bit {
				return
			}
			if B[own] < bit {
				break
			}
		}
	}
	s.c8++
}

func bt2(s *S, y int, l, d, r uint64) {
	bm := s.mask &^ (l | d | r)
	if y == s.sizee {
		if bm != 0 && bm&s.lastmask == 0 {
			s.board[y] = bm
			check(s)
		}
		return
	}
	if y < s.bound1 {
		bm &^= s.sidemask
	} else if y == s.bound2 {
		if d&s.sidemask == 0 {
			return
		}
		if d&s.sidemask != s.sidemask {
			bm &= s.sidemask
		}
	}
	for bm != 0 {
		bit := -bm & bm
		s.board[y] = bit
		bm ^= bit
		bt2(s, y+1, (l|bit)<<1, d|bit, (r|bit)>>1)
	}
}

func bt1(s *S, y int, l, d, r uint64) {
	bm := s.mask &^ (l | d | r)
	if y == s.sizee {
		if bm != 0 {
			s.c8++
		}
		return
	}
	if y < s.bound1 {
		bm &^= 2
	}
	for bm != 0 {
		bit := -bm & bm
		bm ^= bit
		bt1(s, y+1, (l|bit)<<1, d|bit, (r|bit)>>1)
	}
}

func symTask(n, t int) uint64 {
	s := S{sizee: n - 1, topbit: 1 << (n - 1), mask: (1 << n) - 1}
	first, k := t/n, t%n
	if first < n-3 {
		s.bound1 = first + 2
		bit := uint64(1) << s.bound1
		s.board[0], s.board[1] = 1, bit
		l, d, r := (2|bit)<<1, 1|bit, bit>>1
		bm := s.mask &^ (l | d | r)
		if 2 < s.bound1 {
			bm &^= 2
		}
		if n == 3 {
			return 0
		}
		for i := 0; i < k && bm != 0; i++ {
			bm &= bm - 1
		}
		if bm == 0 {
			return 0
		}
		b := bm & -bm
		if s.sizee == 2 {
			s.c8++
		} else {
			bt1(&s, 3, (l|b)<<1, d|b, (r|b)>>1)
		}
		return 8 * s.c8
	}
	b1 := first - (n - 3) + 1
	s.sidemask = s.topbit | 1
	s.lastmask = s.sidemask
	s.endbit = s.topbit >> 1
	for i := 1; i < b1; i++ {
		s.lastmask |= s.lastmask>>1 | s.lastmask<<1
		s.endbit >>= 1
	}
	s.bound1, s.bound2 = b1, n-1-b1
	if s.bound1 >= s.bound2 {
		return 0
	}
	bit := uint64(1) << b1
	s.board[0] = bit
	l, d, r := bit<<1, bit, bit>>1
	bm := s.mask &^ (l | d | r)
	if s.sizee == 1 {
		return 0
	}
	if 1 < s.bound1 {
		bm &^= s.sidemask
	} else if 1 == s.bound2 {
		if d&s.sidemask == 0 {
			return 0
		}
		if d&s.sidemask != s.sidemask {
			bm &= s.sidemask
		}
	}
	for i := 0; i < k && bm != 0; i++ {
		bm &= bm - 1
	}
	if bm == 0 {
		return 0
	}
	b := bm & -bm
	s.board[1] = b
	bt2(&s, 2, (l|b)<<1, d|b, (r|b)>>1)
	return 8*s.c8 + 4*s.c4 + 2*s.c2
}

func queens(n int) uint64 {
	if n < 4 {
		if n == 1 {
			return 1
		}
		return 0
	}
	total := uint64(0)
	for t := 0; t < (n-3+(n-1)/2)*n; t++ {
		total += symTask(n, t)
	}
	return total
}

func matrix(n, r int, seed int64) int64 {
	u, v := make([]int64, n*r), make([]int64, n*r)
	a, bt, out := make([]int64, n*n), make([]int64, n*n), make([]int64, n*n)
	for i := 0; i < n*r; i++ {
		x := int64(i)
		u[i] = (x*7+seed*3)%17 - 8
		v[i] = (x*11+seed*5)%19 - 9
	}
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			bt[j*n+i] = (int64(i*n+j)*13+seed*7)%23 - 11
		}
	}
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			s := int64(0)
			for t := 0; t < r; t++ {
				s += u[i*r+t] * v[j*r+t]
			}
			a[i*n+j] = s
		}
	}
	for i := 0; i < n; i++ {
		for j := 0; j < n; j++ {
			s := int64(0)
			for k := 0; k < n; k++ {
				s += a[i*n+k] * bt[j*n+k]
			}
			out[i*n+j] = s
		}
	}
	sum := int64(0)
	for i := 0; i < n*n; i++ {
		sum += out[i] * int64(1+i%97)
	}
	return sum
}

func main() {
	x := func(i int) uint64 { v, _ := strconv.ParseUint(os.Args[i], 10, 64); return v }
	switch os.Args[1] {
	case "bytes":
		fmt.Println(sieve(true, x(2), x(3)))
	case "bits":
		fmt.Println(sieve(false, x(2), x(3)))
	case "queens":
		fmt.Println(queens(int(x(2))))
	case "matrix":
		fmt.Println(matrix(int(x(2)), int(x(3)), int64(x(4))))
	default:
		os.Exit(2)
	}
}
