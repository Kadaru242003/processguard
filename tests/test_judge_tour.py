"""The judge tour in the web app asks exactly the five questions tools/try_it.py runs offline, and /tour is a page."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

import _m2  # noqa: F401
from test_m2_api import Server

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import try_it  # noqa: E402

from processguard.server import api as API  # noqa: E402


def tour_questions() -> list[str]:
    src = (ROOT / "web" / "src" / "tour.ts").read_text()
    out = []
    for m in re.finditer(r"question:\s*((?:'[^']*'\s*\+?\s*)+),", src):
        out.append("".join(re.findall(r"'([^']*)'", m.group(1))))
    return out


class SameQuestions(unittest.TestCase):
    def test_tour_matches_try_it(self):
        self.assertEqual(tour_questions(), [q for _, q in try_it.QUESTIONS])

    def test_tour_titles_match_try_it(self):
        src = (ROOT / "web" / "src" / "tour.ts").read_text()
        titles = re.findall(r"title: '([^']*)'", src)
        self.assertEqual(titles, [t for t, _ in try_it.QUESTIONS])


class TourRoute(unittest.TestCase):
    def test_tour_falls_back_to_the_app(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "index.html").write_text("<html>pg</html>")
            old = API.WEB_DIST
            API.WEB_DIST = Path(d)
            s = Server()
            try:
                code, body, _ = s.req("GET", "/tour")
                self.assertEqual((code, body), (200, "<html>pg</html>"))
                code, _, _ = s.req("GET", "/tourist")
                self.assertEqual(code, 404)
            finally:
                s.close()
                API.WEB_DIST = old


if __name__ == "__main__":
    unittest.main()
