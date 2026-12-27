"""
Every translation reads back off the page as it was written.

i18n.js translates an element by rendering the translation into it and
reading the element back (translateUnit).  If the two differ, it renders
again on the next pass, and again, for ever: the page freezes.  A no-break
space in a translation did that; tests/test_i18n_messages.py guards the
whitespace.  Here the engine's own render() and keyOf() run, in Chromium,
on every cell of messages.json that an element can show, which also
catches what that test cannot see: a bare "<" in the text (render drops
it) and an inline element left holding no words (it reads back as <n/>).

The engine is a copy of frontend/i18n.js with one line added before its
closing "})();", handing render, keyOf and placeholders out.  Pages come
from a made-up origin through Playwright's routing: no server, no network.
"""

import json
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.e2e.test_user_flows import ROOT, browser  # noqa: F401

FRONTEND = Path(ROOT) / "frontend"
I18N_JS = (FRONTEND / "i18n.js").read_text(encoding="utf-8")
TABLE = json.loads((FRONTEND / "i18n" / "messages.json").read_text(encoding="utf-8"))
ORIGIN = "http://lunalab.test"

EXPOSE = "globalThis.__lunaI18nInternals = { render, keyOf, placeholders };\n"
EXPOSED_ENGINE, EXPOSED = re.subn(r"\}\)\(\);\s*$", lambda _: EXPOSE + "})();\n", I18N_JS)

# A "<" that opens no inline placeholder (<0>, </0>, <0/>).  keyOf writes one
# it reads off a page as "&lt;", so a key holding it never comes from keyOf:
# it is a chart's hover template, an attribute, or a text node beside block
# elements, none of which the engine renders and reads back
BARE_LT = re.compile(r"<(?!/?\d+/?>)")

# For each key: build the element a page would hold (render the key, read it
# back; a key that does not come back as itself is no element's), then
# render each cell into it and read it back, as translateUnit does
READ_BACK = r"""({ languages, messages }) => {
    const { render, keyOf, placeholders } = window.__lunaI18nInternals;
    // A value a script interpolates ({0}): words, as inside <n>…</n> it must be
    const sample = text => text.replace(/\{(\d+)\}/g, (_, n) => 'Tycho' + n);
    // <n>…</n> is an element render rewrites; <n/> one it only moves (here
    // opaque by an id), which on a page may hold words or none: try both
    function kidsFor(key, wordy) {
        const kids = [];
        for (const [, n, closed] of key.matchAll(/<(\d+)(\/?)>/g)) {
            const i = Number(n);
            if (kids[i]) continue;
            kids[i] = document.createElement(closed ? 'span' : 'strong');
            if (closed) {
                kids[i].id = 'kid' + i;
                if (wordy) kids[i].textContent = 'Ab';
            }
        }
        return kids;
    }
    return Object.entries(messages).map(([key, row]) => {
        const source = sample(key);
        const result = { key, element: false, cells: [] };
        for (const wordy of /<\d+\/>/.test(key) ? [false, true] : [false]) {
            const kids = kidsFor(key, wordy);
            const unit = document.createElement('p');
            render(unit, kids, source);
            if (keyOf(unit, kids.slice()).key !== source) continue;
            result.element = true;
            row.forEach((cell, column) => {
                if (cell === null) return;
                const target = sample(cell);
                // The engine leaves a cell whose placeholders differ untranslated
                const kept = placeholders(target) === placeholders(source);
                if (kept) render(unit, kids, target);
                result.cells.push({ language: languages[column], cell, target,
                                    back: kept ? keyOf(unit, kids.slice()).key : null });
            });
        }
        return result;
    });
}"""


def exposed_engine():
    if EXPOSED != 1:
        pytest.fail("frontend/i18n.js no longer ends with '})();': "
                    "change how this test reaches render() and keyOf()")
    return EXPOSED_ENGINE


@contextmanager
def engine_page(browser, script, table, body=""):
    """A page holding `body` and then the engine `script`, in Chinese, with `table` as its messages."""
    html = ('<!doctype html><html lang="en"><head><title>i18n</title></head>'
            f'<body>{body}<script src="/static/i18n.js"></script></body></html>')

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/static/i18n.js":
            route.fulfill(content_type="application/javascript; charset=utf-8", body=script)
        elif path == "/static/i18n/messages.json":
            route.fulfill(content_type="application/json; charset=utf-8", body=json.dumps(table))
        else:
            route.fulfill(content_type="text/html; charset=utf-8", body=html)

    ctx = browser.new_context()
    ctx.add_init_script("try { localStorage.setItem('lunalab_lang', 'zh-TW'); } catch (_) {}")
    ctx.route(f"{ORIGIN}/**", serve)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(f"{ORIGIN}/")
        page.evaluate("() => window.LunaI18n.ready")
        yield page, errors
    finally:
        ctx.close()


@pytest.fixture(scope="module")
def read_back(browser):
    with engine_page(browser, exposed_engine(), TABLE) as (page, errors):
        rows = page.evaluate(READ_BACK, TABLE)
        assert errors == []
    return rows


def test_every_translation_reads_back_as_it_was_written(read_back):
    changed, unchecked = [], []
    for row in read_back:
        for cell in row["cells"]:
            if cell["back"] is None:
                unchecked.append(f"[{cell['language']}] {row['key']!r}: {cell['cell']!r}")
            elif cell["back"] != cell["target"]:
                changed.append(f"[{cell['language']}] {row['key']!r}\n"
                               f"    written   {cell['target']!r}\n"
                               f"    read back {cell['back']!r}")
    assert not changed, (
        "the engine would rewrite these for ever and freeze the page (write '<' as &lt;, "
        "keep words inside every <n>…</n>, use plain spaces):\n" + "\n".join(dict.fromkeys(changed)))
    assert not unchecked, (
        "placeholders differ from the key, so the engine leaves these untranslated:\n"
        + "\n".join(dict.fromkeys(unchecked)))


def test_the_only_keys_left_out_are_ones_keyof_never_reads(read_back):
    # Any other key no element gives is one the engine never finds on a page:
    # its cells would go unchecked here, and unused there
    stray = [row["key"] for row in read_back if not row["element"] and not BARE_LT.search(row["key"])]
    assert not stray, "no page element gives these keys:\n" + "\n".join(map(repr, stray))
    assert any(row["element"] for row in read_back)


CAP = 100
# Counts the engine's rewrites of #unit, and stops it at CAP so a loop ends
COUNT_REWRITES = """<script>
    window.__rewrites = 0;
    (() => {
        const unit = document.getElementById('unit');
        const replace = Element.prototype.replaceChildren;
        Element.prototype.replaceChildren = function (...nodes) {
            if (this === unit && ++window.__rewrites >= %d) throw new Error('rewritten %d times');
            return replace.apply(this, nodes);
        };
    })();
</script>""" % (CAP, CAP)

HERE = '<p id="unit">Something hit the Moon <strong>here</strong>.</p>'
DEPTH = '<p id="unit">Depth below 5 km</p>'
CASES = [
    # what, key, the element on the page, its translation, what it shows (None: rewritten for ever)
    ("as written", "Something hit the Moon <0>here</0>.", HERE, "有東西撞上了月球，<0>就在這裡</0>。",
     "有東西撞上了月球，就在這裡。"),
    ("an escaped <", "Depth below 5 km", DEPTH, "深度 &lt; 5 km", "深度 < 5 km"),
    ("a no-break space", "Depth below 5 km", DEPTH, "深度小於 5\u00a0km", None),
    ("a bare <", "Depth below 5 km", DEPTH, "深度 < 5 km", None),
    ("an inline element with no words", "Something hit the Moon <0>here</0>.", HERE,
     "有東西撞上了月球，<0>3</0>。", None),
]


@pytest.mark.parametrize("key,element,cell,shown", [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_the_check_flags_just_what_the_engine_rewrites_for_ever(browser, key, element, cell, shown):
    table = {"languages": TABLE["languages"], "messages": {key: [None, cell]}}
    with engine_page(browser, exposed_engine(), table) as (page, _):
        [row] = page.evaluate(READ_BACK, table)
    flagged = any(c["back"] != c["target"] for c in row["cells"])

    # The engine as served, on a page holding that element
    with engine_page(browser, I18N_JS, table, body=element + COUNT_REWRITES) as (page, errors):
        rewrites = page.evaluate("() => new Promise(done => setTimeout(() => done(window.__rewrites)))")
        text = page.text_content("#unit")
    if shown is None:
        assert flagged, "the check passed a translation the engine rewrites for ever"
        assert rewrites >= CAP, (
            f"the engine settled after {rewrites} rewrite(s): if translateUnit no longer rewrites "
            "a translation that reads back changed, update this test and its docstring")
        assert errors and all(f"rewritten {CAP} times" in error for error in errors), errors
    else:
        assert not flagged, "the check flagged a translation the engine settles on"
        assert rewrites < CAP and errors == [], (rewrites, errors)
        assert text == shown
