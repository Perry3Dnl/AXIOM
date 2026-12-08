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
        self.assertIn("display:flex", out)
        self.assertNotIn("<script", out)
        self.assertEqual(out, render(app))

    def test_state_rejected(self):
        app, rep = compile_text('column theme.screen\n  Button "UP" on: n = 0')
        with self.assertRaises(UIError):
            render(app)

    def test_escaped_text(self):
        app, rep = compile_text('column theme.screen\n  Text "A & B" overflow: wrap', state='')
        # Shared parser may restrict glyphs; the existing font includes ampersand.
        self.assertEqual(rep.errors, [])
        self.assertIn("A &amp; B", render(app))
