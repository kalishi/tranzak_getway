"""The documentation must follow the code: valid examples, real methods, working links."""

import ast
import importlib.util
import inspect
import pathlib
import re
import unittest

import tranzakht
from tranzakht import TranzakClient

ROOT = pathlib.Path(__file__).parent.parent
PAGES = [ROOT / "README.md", ROOT / "docs" / "guide.fr.md"]
BLOCK = re.compile(r"^```python\n(.*?)^```", re.M | re.S)
REPOSITORY = "https://github.com/kalishi/tranzak_getway/blob/main/"


def slug(title):
    """The anchor GitHub gives to a heading."""
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def examples():
    for page in PAGES:
        for code in BLOCK.findall(page.read_text(encoding="utf-8")):
            yield page.name, code, ast.parse(code)


class TestDocs(unittest.TestCase):
    def test_calls_match_the_real_signatures(self):
        client = TranzakClient("tk_test_x")
        self.addCleanup(client.close)
        checked = 0
        for page, _, tree in examples():
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call) or not ast.unparse(call.func).startswith("client."):
                    continue
                method = client
                for part in ast.unparse(call.func).split(".")[1:]:
                    method = getattr(method, part)
                with self.subTest(page=page, call=ast.unparse(call)[:80]):
                    inspect.signature(method).bind(*call.args, **{word.arg: 0 for word in call.keywords})
                checked += 1
        self.assertGreater(checked, 30)

    def test_imports_exist(self):
        for page, _, tree in examples():
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == "tranzakht":
                    for name in node.names:
                        self.assertIn(name.name, tranzakht.__all__, page)

    def test_links(self):
        for page in [*PAGES, ROOT / "CHANGELOG.md"]:
            text = page.read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)\s]+)\)", text):
                with self.subTest(page=page.name, link=target):
                    if target.startswith(REPOSITORY):
                        path, _, anchor = target[len(REPOSITORY):].partition("#")
                        file = ROOT / path
                    elif target.startswith("http"):
                        continue
                    else:
                        path, _, anchor = target.partition("#")
                        file = page.parent / path if path else page
                    self.assertTrue(file.is_file())
                    if anchor:
                        titles = re.findall(r"^#+ (.+)$", file.read_text(encoding="utf-8"), re.M)
                        self.assertIn(anchor, [slug(title) for title in titles])

    def test_reference_is_up_to_date(self):
        path = ROOT / "docs" / "make_reference.py"
        spec = importlib.util.spec_from_file_location("make_reference", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(
            module.OUTPUT.read_text(encoding="utf-8"), module.render(), "Run: python docs/make_reference.py"
        )
        self.assertNotIn("`\n\n\n", module.render(), "A public method has no docstring")


if __name__ == "__main__":
    unittest.main()
