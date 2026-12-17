"""Tests for pure-Python Nuxt devalue parser."""

import unittest

from crawlers.nuxt_parser import NuxtParseError, extract_nuxt_payload


class TestNuxtParser(unittest.TestCase):
    def test_iife_with_prologue_assignments(self):
        html = (
            '<script>window.__NUXT__=(function(a,b,c){'
            'b.name="Test\\u002FMovie";c[0]={id:1,ok:true,empty:a};'
            'return {meta:b,items:c,missing:void 0}'
            '}(null,{},Array(1)));</script>'
        )
        parsed = extract_nuxt_payload(html)
        self.assertEqual(parsed["meta"]["name"], "Test/Movie")
        self.assertEqual(parsed["items"][0], {"id": 1, "ok": True, "empty": None})
        self.assertIsNone(parsed["missing"])

    def test_plain_object_payload(self):
        html = '<script>window.__NUXT__={a:1,b:["x",false,-2.5]};</script>'
        parsed = extract_nuxt_payload(html)
        self.assertEqual(parsed, {"a": 1, "b": ["x", False, -2.5]})

    def test_missing_marker_raises(self):
        with self.assertRaises(NuxtParseError):
            extract_nuxt_payload("<html><body>no nuxt</body></html>")


if __name__ == "__main__":
    unittest.main()
