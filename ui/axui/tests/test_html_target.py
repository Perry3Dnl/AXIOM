"""HTML compatibility output tests, discovered by the existing UI suite."""
import unittest
from pathlib import Path
from test_axui import compile_text, ROOT
import screen, check
from html_target import render
from common import UIError

class HtmlTargetTests(unittest.TestCase):
    def test_demo(self):
        app = screen.App(str(ROOT / "ui/apps/web/demo.axu"))
        self.assertEqual(check.compile_app(app).errors, [])
        out = render(app)
        self.assertIn("<!doctype html>", out)
        self.assertIn("ONE LANGUAGE. EVERY SYSTEM.", out)
        self.assertIn("EXONOMS", out)
        self.assertIn("EAM", out)
        self.assertIn("THIS PAGE IS GENERATED FROM EXONOMS UI SOURCE.", out)
        self.assertNotIn(">AXIOM<", out)
        self.assertNotIn(">AAM<", out)
        self.assertIn("display:flex", out)
        self.assertIn("display:grid", out)
        self.assertIn("grid-template-columns:repeat(2,minmax(0,1fr))", out)
        self.assertIn("@media (width >= 1024px)", out)
        self.assertNotIn("<script", out)
        self.assertEqual(out, render(app))

    def test_state_rejected(self):
        app, rep = compile_text('column theme.screen\n  Button "UP" on: n = 0')
        with self.assertRaises(UIError):
            render(app)

    def test_escaped_text(self):
        app, rep = compile_text('column theme.screen\n  Text "A < B" overflow: wrap', state='')
        # Use a glyph supported by the shared native font.
        self.assertEqual(rep.errors, [])
        self.assertIn("A &lt; B", render(app))
