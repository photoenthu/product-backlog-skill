"""factory_mock: the check of a mock page, and the file it is kept in. No run
is started."""
import json
import os
import random
import sys
import tempfile
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_mock as mocks  # noqa: E402
import factory_store as store  # noqa: E402

RUN = "20261226T100000Z-wireframe-BL-001"
PNG = "data:image/png;base64,iVBORw0KGgo="
PAGE = f"""<!DOCTYPE html>
<!-- a note of the run's own -->
<html lang="en"><head><title>Reset your password</title><style>
/* the <header> */
:root {{ --accent: rgb(20, 90, 200); }}
body {{ margin: 0 auto; background: linear-gradient(#fff, #eef); }}
a:not(:hover) > b {{ width: calc(100% - 2rem); background: url("{PNG}"); }}
@media (max-width: 600px) {{ main {{ padding: 8px; }} }}
</style></head>
<body class="page"><main>
<h1>Reset &amp; go</h1>
<svg viewBox="0 0 10 10" width="20" fill="none"><path d="M0 0L9 9" stroke="#333"/></svg>
<img alt="Logo" src="{PNG}">
<label for="e">Email</label><input id="e" type="email" placeholder="you@example.com" required>
<button type="submit" class="go" style="color: var(--accent)">Send link</button>
<ul><li>One<li aria-current="page" data-n="2">Two</ul>
<a href="#top">Back</a>
</main></body></html>
"""


def item(run=RUN, state="made", item_id="BL-001"):
    return {"id": item_id, "factory": {"wireframe": {"mock": {
        "state": state, "at": "2026-12-26T10:00:00Z", "run": run}}}}


class CheckTest(unittest.TestCase):
    def body(self, inner):
        return mocks.checked(f"<!doctype html><html><body>{inner}</body></html>")

    def refused(self, inner, words):
        page, problems = self.body(inner)
        self.assertIsNone(page, inner)
        self.assertIn(words, problems, inner)

    def test_an_ordinary_page_passes_and_is_written_again(self):
        page, problems = mocks.checked(PAGE)
        self.assertEqual(problems, [])
        self.assertTrue(page.startswith("<!doctype html>\n<html lang=\"en\"><head><title>"))
        for words in ("Reset &amp; go", f'url("{PNG}")', f'src="{PNG}"', "Send link",
                      '<path d="M0 0L9 9" stroke="#333"></path></svg>', 'data-n="2"',
                      '<a href="#top">Back</a>', "@media (max-width: 600px)"):
            self.assertIn(words, page)
        self.assertNotIn("<!--", page)
        self.assertNotIn("/*", page)
        self.assertIn('style="color: var(--accent)" type="button">Send link', page)
        self.assertEqual(mocks.checked(page), (page, []))       # what is served is checked again

    def test_elements_that_are_not_on_the_list(self):
        for name in sorted(mocks.NAMED):
            with self.subTest(name=name):
                self.refused(f"<{name}>x</{name}>", f"<{name}> is not allowed")
        self.refused("<x-secret-word>", "it holds an element that is not on the list")
        for inner in ("<style>a{}</style>", "<title>x</title>", "<a href='#'>x</a>", "<svg></svg>",
                      "<div>x</div>", "<script>1</script>"):
            with self.subTest(in_svg=inner):
                self.assertIsNone(self.body(f"<svg>{inner}</svg>")[0])
        self.refused("<circle r='1'>", "<circle> is not allowed")       # a shape outside an svg

    def test_what_a_browser_would_read_as_leaving_an_svg_is_refused(self):
        for inner in ("<div><svg><g></div>", "<svg></p>", "<svg></br>", "<svg><g></svg></g><svg>",
                      "<svg>", "<style>a{"):
            with self.subTest(inner=inner):
                self.assertIsNone(mocks.checked("<!doctype html>" + inner)[0])

    def test_a_handler_and_an_address_are_refused_whatever_they_stand_on(self):
        for inner in ("<p onclick='x'>", "<img src='data:image/png;base64,AA==' onerror=x>",
                      "<svg onload=x></svg>", "<svg><path onclick=x></svg>", "<p ONCLICK=x>"):
            self.refused(inner, "an on... attribute is not allowed")
        out = ("an address leads out of the page: a link may only be #..., a picture only "
               "data:image/")
        for inner in ("<a href='https://example.com'>x</a>", "<a href='/settings'>x</a>",
                      "<a href='javascript:alert(1)'>x</a>", "<a href=' #x'>x</a>", "<a href>x</a>",
                      "<a href='#a:b'>x</a>", "<img src='https://example.com/x.png'>",
                      "<img src='data:image/svg+xml;base64,AA=='>", "<img src='data:text/html,x'>",
                      "<img srcset='x.png 2x'>", "<button formaction='/x'>x</button>",
                      "<a href='#x' ping='/x'>x</a>", "<table background='x.png'></table>",
                      "<svg><path xlink:href='#x'></svg>", "<p src='#x'>"):
            with self.subTest(inner=inner):
                self.refused(inner, out)

    def test_a_style_reaches_nothing(self):
        for style, words in (
                ("@import 'x.css';", "a style holds an @ rule that is not on the list"),
                ("@font-face{}", "a style holds an @ rule that is not on the list"),
                ("a{background:url(https://example.com/x.png)}",
                 "a style names an address: only a picture written as data: is allowed"),
                ("a{background:URL( 'x.png' )}",
                 "a style names an address: only a picture written as data: is allowed"),
                ("a{background:url(data:image/svg+xml;base64,AA==)}",
                 "a style names an address: only a picture written as data: is allowed"),
                ("a{background:u\\72l(x)}", "a style holds a backslash or a <"),
                ("a{background:ur/**/l(x)}", "a style uses a function that is not on the list"),
                ("a{background:image-set('x.png' 1x)}",
                 "a style uses a function that is not on the list"),
                ("a{width:expression(1)}", "a style uses a function that is not on the list"),
                ("a{} /* never ends", "a style holds a comment that does not end"),
                ("a{content:'<'}", "a style holds a backslash or a <")):
            with self.subTest(style=style):
                self.refused(f"<style>{style}</style>", words)
                attribute = style.replace('"', "'").replace("'", "&#39;").replace("<", "&lt;")
                self.refused(f"<p style='{attribute}'>x</p>", words)
        self.refused("<svg><path fill='url(#x)'></svg>",
                     "a style names an address: only a picture written as data: is allowed")

    def test_other_attributes_are_left_out_and_buttons_do_nothing(self):
        page, problems = self.body(
            '<p align="left" contenteditable popover target="x" class="a" class="b">x</p>'
            '<button type="reset" form="f">Go</button><input type="submit" value="Go" autofocus>')
        self.assertEqual(problems, [])
        self.assertIn('<body><p class="a">x</p><button type="button">Go</button>'
                      '<input type="submit" value="Go"></body>', page)
        for kind in ("file", "image", "hidden", "x"):
            self.refused(f"<input type='{kind}'>", "an input has a type that is not on the list")

    def test_text_is_escaped_whatever_the_parser_made_of_it(self):
        page, _ = self.body('&lt;script&gt; <p title="&quot;&gt;&lt;script&gt;">a &amp;lt; b</p>')
        self.assertIn("&lt;script&gt; ", page)
        self.assertIn('title="&quot;&gt;&lt;script&gt;">a &amp;lt; b</p>', page)
        self.assertNotIn("<script", page)

    def test_what_is_no_page(self):
        for text, words in (
                (None, "it is empty"), (5, "it is empty"), ("  ", "it is empty"),
                ("a\x00b", "it holds a control character"),
                ("a\ud800b", "it holds a control character"),
                ("<!doctype html SYSTEM 'x'>",
                 "a declaration other than <!doctype html> is not allowed"),
                ("<?xml version='1.0'?>x", "a processing instruction is not allowed"),
                ("<title><b>x</b></title>", None)):
            with self.subTest(text=text):
                page, problems = mocks.checked(text)
                if words is None:       # an older parser reads the tag, a newer one text
                    self.assertTrue(page is None or "<b>" not in page)
                else:
                    self.assertEqual((page, problems), (None, [words]))

    def test_what_the_parser_cannot_read_never_raises(self):
        """Python 3.9's parser raises NotImplementedError for some of these."""
        for text in ("<![", "<![x", "<![%", "<p><![ x", "<![x["):
            with self.subTest(text=text):
                page, problems = mocks.checked(text)
                self.assertEqual(page is None, bool(problems))

    def test_a_control_character_written_as_an_entity_is_left_out(self):
        """Left out before anything is checked: what it stood between is then
        read as the browser will read it."""
        for code in ("&#12;", "&#129;", "&#x8d;", "&#127;"):
            with self.subTest(code=code):
                page, problems = self.body(f"<p title='a{code}b' style='color:r{code}ed'>c{code}d</p>"
                                           f"<a href='#x{code}y'>e</a><textarea>f{code}g</textarea>")
                self.assertEqual(problems, [])
                self.assertIn('<p title="ab" style="color:red">cd</p><a href="#xy">e</a>'
                              "<textarea>fg</textarea>", page)
                self.assertEqual(mocks.checked(page), (page, []))
                self.refused(f"<p style='background:u{code}rl(//x)'>x</p>",
                             "a style names an address: only a picture written as data: is allowed")
                self.refused(f"<p style='a:/{code}* x'>x</p>",
                             "a style holds a comment that does not end")

    def test_a_page_with_a_control_character_never_comes_out(self):
        with mock.patch.object(mocks, "_plain", lambda text: text):     # a way in nobody saw
            self.assertEqual(self.body("a&#12;b"), (None, ["it holds a control character"]))

    # What is repeated to PAGE_MAX: (before it, the piece, after it).
    REPEATED = (
        [("<style>", piece, end) for end in ("</style>", "x}</style>", "") for piece in (
            "a", "-", "{", "}", ";", ":", "(", ")", "a(", "/*", "/* ", "/**/", "*/", "/", "*", "@",
            "@media ", "@a", "url(", "url(data:image/png;base64,A)", "url( ", "\\", "&", "'", '"',
            " ", "\n", "calc(", "a{}", "&#12;")]
        + [("<style>a{b:url(" + quote + "data:image/png;base64,A", piece, end + "}</style>")
           for quote in ("", '"') for piece in ("A", " ", "A ", " =")
           for end in ("", ")", "x)", '")', '" x')]
        + [(before, piece, after) for before, after in (
            ("<p style='", "'>x</p>"), ("<p title='", "'>x</p>"), ("<svg><path d='", "'></path></svg>"),
            ("<svg class='", "'></svg>"), ("<a href='#", "'>x</a>"),
            ("<img src='data:image/png;base64,", "'>"), ("<title>", "</title>"),
            ("<textarea>", "</textarea>"), ("<!--", "-->"), ("<p ", ">"))
           for piece in ("a", "a ", " ", "/* ", "(", "a(", "url(", "&", "&#12;", "&amp;", "A", "a=1 ",
                         "a=b on=c ")]
        + [("", piece, after) for after in ("", "</i>", "</svg>") for piece in (
            "<b>", "<p>", "</i>", "<b></b>", "<b></i>", "<svg>", "<svg></svg>", "<ul><li>", "<br>",
            "<b/>", "<script>", "<x>", "</x>", "<style></style>", "<title></title>", "&", "&#12;",
            "&lt;", "a", " ", ">", '"', "<!---->", "<!doctype html>", "<p a=1 b='2'>")]
        + [("<svg>", piece, after) for after in ("", "</svg>") for piece in (
            "<g>", "</g>", "<g></g>", "<path/>", "</b>", "a")]
        + [("<b>" * 9000, "</i>", ""), ("<b>" * 9000, "</b>", ""), ("<svg>" + "<g>" * 9000, "<g/>", "")])
    # Never closed: the parser of an older Python is slow by itself on these
    # (up to half a minute), and nothing here can help it.
    UNCLOSED = [("", piece, "") for piece in (
        "<", "<a ", "<a a ", "<p/", "</", "</a ", "<!", "<!--", "<?", "<![", "<a b='", "<a b=", "<a\n",
        "<style>", "<title>", "<textarea>", "<style></", "<title></", "&#", "]]>")]

    def test_no_page_within_the_size_takes_long(self):
        """The editor's status reads and checks a kept page each time."""
        for before, piece, after in self.REPEATED + (
                self.UNCLOSED if sys.version_info >= (3, 14) else []):
            room = mocks.PAGE_MAX - len(before) - len(after)
            page = before + piece * (room // len(piece)) + after
            start = time.perf_counter()
            mocks.checked(page)
            took = time.perf_counter() - start
            self.assertLess(took, 2, (before[:40], piece, after))

    def test_the_size_is_bounded_before_and_after(self):
        self.assertEqual(mocks.PAGE_MAX, 65536)
        self.assertEqual(mocks.checked("x" * 65537),
                         (None, ["it is 65,537 bytes, at most 65,536 allowed"]))
        self.assertIsNotNone(mocks.checked("x" * 65000)[0])
        self.assertIn("at most 65,536 allowed", mocks.checked("&" * 60000)[1][0])

    def test_no_problem_repeats_the_page(self):
        secret = "sekret"
        for inner in (f"<{secret}>", f"<p on{secret}=1>", f"<a href='/{secret}'>",
                      f"<style>@{secret}</style>", f"<style>a{{b:{secret}(1)}}</style>",
                      f"<!{secret}>", f"<?{secret}>", f"<input type={secret}>"):
            with self.subTest(inner=inner):
                page, problems = self.body(inner)
                self.assertTrue(page is None or secret not in page)
                self.assertNotIn(secret, json.dumps(problems))
        many = "".join(f"<{name}>" for name in sorted(mocks.NAMED))
        self.assertEqual(len(self.body(many)[1]), mocks.PROBLEMS_MAX)

    def test_nothing_but_the_lists_ever_comes_out(self):
        """Pages put together at random from awkward pieces: never a raise, and
        what passes holds only what is on the lists and passes again."""
        pieces = ["<svg>", "</svg>", "<style>", "</style>", "<p>", "</p>", "<title>", "</title>",
                  "<textarea>", "</textarea>", "<script>", "<", ">", "&lt;script&gt;", "/*", "*/",
                  "<a href='#x'>", "<p title='</title><script>'>", "url(", ")", "x", "]]>", "<!--",
                  "-->", "<![CDATA[", "<path d='M0'>", "</br>", "<select>", "</div", "\n", "'",
                  "&#12;", "&#129;", "&#x8d;", "<p title='a&#12;b' style='c:u&#129;rl&#x8d;(x)'>",
                  "<p style='c:d&#12;'>", "<style>a{b:&#12;c}</style>",
                  "<table>", "<p style='color:red'>", "&#60;img src=x&#62;", "@media", "{}"]
        rolls = random.Random(23)

        class Reader(HTMLParser):
            def handle_starttag(reader, tag, attrs):
                self.assertIn(tag, mocks.ELEMENTS | mocks.SHAPES)
                for name, value in attrs:
                    self.assertFalse(name.startswith("on") or name in ("src", "srcset"), name)
                    if name == "href":
                        self.assertTrue(mocks.INSIDE.fullmatch(value))

        passed = 0
        for _ in range(4000):
            page, problems = mocks.checked("".join(rolls.choices(pieces, k=rolls.randint(1, 9))))
            self.assertEqual(page is None, bool(problems))
            if page is not None:
                passed += 1
                self.assertEqual(mocks.checked(page), (page, []))
                Reader().feed(page)
        self.assertGreater(passed, 400)


class FileTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name).resolve() / "docs" / "backlog" / "product-backlog.json"
        self.folder = store.runs_dir(self.path) / RUN
        self.folder.mkdir(parents=True)
        self.page = mocks.checked(PAGE)[0]

    def gone(self, *rows):
        [row] = rows or [item()]
        self.assertIsNone(mocks.read(self.path, row))

    def test_a_page_is_kept_and_read(self):
        self.gone()
        mocks.keep(self.path, RUN, self.page)
        self.assertEqual(os.listdir(self.folder), [mocks.PAGE_FILE])
        self.assertEqual(mocks.read(self.path, item()), self.page)

    def test_only_a_run_of_this_items_drawing_is_opened(self):
        mocks.keep(self.path, RUN, self.page)
        for run in ("../" + RUN, RUN + "/..", RUN + "\n", "", None, 5, [RUN], "/etc", ".",
                    RUN.replace("wireframe", "build"), RUN.replace("BL-001", "BL-002")):
            with self.subTest(run=run):
                self.gone(item(run=run))
        self.gone(item(state="asked"))
        self.gone(item(state="failed"))
        self.gone(item(item_id="BL-002"))
        for odd in (None, 5, [], {}, {"id": "BL-001"}, {"id": "BL-001", "factory": 5},
                    {"id": "BL-001", "factory": {"wireframe": {"mock": 5}}},
                    {"id": 5, "factory": item()["factory"]}):
            self.gone(odd)

    def test_the_file_on_disk_is_not_trusted(self):
        target = self.folder / mocks.PAGE_FILE
        for words, write in (
                ("a script", lambda: target.write_text("<script>1</script>")),
                ("not text", lambda: target.write_bytes(b"\xff\xfe"))):
            with self.subTest(words=words):
                write()
                self.assertIsNone(mocks.read(self.path, item()))
        target.write_text("x" * (mocks.PAGE_MAX + 1))
        self.gone()
        target.write_text("")
        self.gone()

    def test_no_link_is_followed(self):
        outside = self.path.parent / "page.html"
        outside.write_text(self.page)
        (self.folder / mocks.PAGE_FILE).symlink_to(outside)
        self.gone()
        os.unlink(self.folder / mocks.PAGE_FILE)
        mocks.keep(self.path, RUN, self.page)
        moved = self.folder.with_name("moved")
        self.folder.rename(moved)
        self.folder.symlink_to(moved)
        self.gone()
        self.folder.unlink()
        self.gone()                             # upkeep took it, or another computer made it
        (self.folder / mocks.PAGE_FILE).mkdir(parents=True)
        self.gone()


if __name__ == "__main__":
    unittest.main()
