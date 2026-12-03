"""Several rigid bodies, touch, hold and release in the native port (native.axc), run as ARM64 in Unicorn.
TEST CODE ONLY: Python sets up scenes through the AXIOM entry points and reads the buffer.

python3 core/physics/water/test_bodies.py     # a few minutes

These extend the solver of PR #110 (one body, no outside input), so there is no reference run to compare
against bit for bit. test_native.py still checks that a scene with one body and no input is unchanged.
"""
import math
import unittest

import test_native as T

S = 4096
X, Y, U, V, REST, BOD = 2, 3, 4, 5, 7, 43


class Bodies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = T.machine()
        cls.cap = cls.m.call("axiom:wnCap")

    def call(self, name, *a):
        v = self.m.call("axiom:" + name, *a, limit=10 ** 12)
        self.assertFalse(self.m.fault, name)
        return v - (1 << 64) if v >= 1 << 63 else v

    def arr(self, a, n):
        return T.words(self.m, 64 + a * self.cap, n)

    def scene(self):
        """10-wide pool, 5 rows of water. Body 0: a light hull (bottom 4 samples + 2 walls), body 1: a 3 x 1 log."""
        c = self.call
        c("wnReset"); c("wnWalls", 10, 16); c("wnBlock", 1, 0, 0, 10, 5)
        self.assertEqual(c("wnBodyOpen", 300000), 0)
        for col, row in ((1, 7), (2, 7), (3, 7), (4, 7), (1, 8), (4, 8)):
            c("wnBodyAdd", S * col + 2048, S * row + 2048)
        self.assertEqual(c("wnBodyClose"), 0)
        self.assertEqual(c("wnBody", 6, 7, 3, 1, 600000), 1)
        c("wnFinish", 0, 2, 128, 400000)          # no sleep: every tick is solved
        self.n = c("wnN")
        return self.n

    def body(self, b):
        bod = self.arr(BOD, self.n)
        return [i for i in range(self.n) if bod[i] == b]

    def shape(self, ids):
        x, y = self.arr(X, self.n), self.arr(Y, self.n)
        return [math.hypot(x[i] - x[j], y[i] - y[j]) for i in ids for j in ids if i < j]

    def ticks(self, t, k=4):
        for _ in range(t):
            self.call("wnTick", k)
            self.assertEqual(T.words(self.m, 13, 1)[0], 0, "neighbour list overflow")

    def test_two_bodies_float_independently(self):
        self.scene()
        hull, log = self.body(0), self.body(1)
        self.assertEqual((len(hull), len(log), self.call("wnBodies")), (6, 3, 2))
        rest = {0: self.shape(hull), 1: self.shape(log)}
        self.ticks(160)
        y = self.arr(Y, self.n)
        for b, ids in ((0, hull), (1, log)):
            worst = max(abs(a - r) for a, r in zip(self.shape(ids), rest[b]))
            self.assertLess(worst, 32, f"body {b} lost its shape by {worst:.1f} units")
        water = [i for i, p in enumerate(self.arr(0, self.n)) if p == 1]
        top = sorted(y[i] for i in water)[-5]
        hull_bottom = min(y[i] for i in hull[:4]) / S
        log_bottom = min(y[i] for i in log) / S
        print(f"\n  two bodies, 160 ticks: water top {top / S:.2f} sp, hull bottom {hull_bottom:.2f} sp, "
              f"log bottom {log_bottom:.2f} sp", end="")
        self.assertGreater(hull_bottom, 2.5)      # neither sank to the floor
        self.assertGreater(log_bottom, 2.5)
        self.assertLess(max(y[i] for i in hull + log) / S, 9.5)   # nor flew away

    def test_hold_and_release(self):
        self.scene()
        log = self.body(1)
        x0, y0 = self.arr(X, self.n), self.arr(Y, self.n)
        tx, ty = self.call("wnBodyX", 1), self.call("wnBodyY", 1) + 2 * S
        self.call("wnHold", 1, tx, ty)
        self.ticks(3)
        x1, y1 = self.arr(X, self.n), self.arr(Y, self.n)
        # Placed exactly: every sample moved by the same shift, centroid on the target.
        self.assertEqual(self.call("wnBodyX", 1), tx)
        self.assertEqual(self.call("wnBodyY", 1), ty)
        self.assertEqual(len({(x1[i] - x0[i], y1[i] - y0[i]) for i in log}), 1)
        # Push it down into the water while held: the water moves, the log does not give way.
        for step in range(1, 25):
            self.call("wnHold", 1, tx, ty - step * 1024)
            self.ticks(1)
            self.assertEqual(self.call("wnBodyY", 1), ty - step * 1024)
        held_y = self.call("wnBodyY", 1)
        yw = self.arr(Y, self.n)
        water = [i for i, p in enumerate(self.arr(0, self.n)) if p == 1]
        self.assertGreater(max(yw[i] for i in water), max(y0[i] for i in water) + 1024)   # water level rose
        self.call("wnRelease", 1, 300, 0)
        v = self.arr(U, self.n)
        self.assertEqual({v[i] for i in log}, {300})
        x_at = self.call("wnBodyX", 1)
        self.ticks(1)
        u = self.arr(U, self.n)
        mean_u = sum(u[i] for i in log) / len(log)
        self.ticks(4)
        moved = (self.call("wnBodyX", 1) - x_at) / S
        print(f"\n  hold: placed exactly for 27 ticks, released in the water at {held_y / S:.2f} sp with u = 300; "
              f"after one tick mean u = {mean_u:.0f} (water drag), {moved:.2f} sp to the right after 5", end="")
        self.assertTrue(0 < mean_u <= 300)
        self.assertGreater(moved, 0.1)
        self.assertEqual(self.call("wnHeldBody", 1), 0)

    def test_push_moves_the_whole_body(self):
        self.scene()
        hull = self.body(0)
        self.ticks(5)
        rest = self.shape(hull)
        self.call("wnPushBody", 0, 0, -400)
        v = self.arr(V, self.n)
        self.assertEqual({v[i] for i in hull}, {-400})
        self.ticks(3)
        worst = max(abs(a - r) for a, r in zip(self.shape(hull), rest))
        self.assertLess(worst, 32)

    def test_list_overflow_is_counted_and_safe(self):
        c = self.call
        c("wnReset"); c("wnWalls", 6, 10)
        for _ in range(5):
            c("wnBlock", 1, 0, 0, 6, 4)          # five packets on every site: 44 within reach
        c("wnFinish", 0, 2, 128, 400000)
        c("wnTick", 2)
        over = T.words(self.m, 13, 1)[0]
        self.assertGreater(over, 0)
        for _ in range(5):
            c("wnTick", 2)
        self.assertGreaterEqual(T.words(self.m, 30, 1)[0], over)
        print(f"\n  overflow: {over} lists over the cap in the first tick; the run goes on", end="")


if __name__ == "__main__":
    unittest.main(verbosity=2)
