"""The operator pages are served under a strict CSP; these checks keep the wiring honest.

No browser is needed: duplicate ids, a renamed element, an inline style or a page asset that is not
in STATIC_FILES all show up as a broken console page on the car, not as a backend test failure.
"""
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from yachiyo_operator.http_api import STATIC_FILES

WEB = Path(__file__).resolve().parents[1] / "web"
PAGES = {"index.html": "app.js", "display.html": "display.js"}


class _Ids(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        value = dict(attrs).get("id")
        if value:
            self.ids.append(value)


def ids_of(page: str):
    parser = _Ids()
    parser.feed((WEB / page).read_text(encoding="utf-8"))
    return parser.ids


@pytest.mark.parametrize("page", PAGES)
def test_ids_are_unique(page):
    ids = ids_of(page)
    assert ids, f"{page} has no ids at all"
    assert len(ids) == len(set(ids)), f"duplicate ids in {page}: {sorted({i for i in ids if ids.count(i) > 1})}"


@pytest.mark.parametrize("page,script", PAGES.items())
def test_scripts_only_touch_ids_that_exist(page, script):
    source = (WEB / script).read_text(encoding="utf-8")
    refs = set(re.findall(r"\$\('([^']+)'\)", source)) | set(re.findall(r"getElementById\('([^']+)'\)", source))
    missing = sorted(refs - set(ids_of(page)))
    assert not missing, f"{script} references ids missing from {page}: {missing}"


def test_every_referenced_asset_is_served():
    served = set(STATIC_FILES.values())
    for name in served:
        assert (WEB / name).is_file(), f"STATIC_FILES names a missing file: {name}"
    assert {"index.html", "display.html", "app.js", "display.js", "common.js", "map.js",
            "style.css", "theme-init.js", "favicon.svg"} <= served


def test_third_party_ui_is_self_hosted():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    display = (WEB / "display.html").read_text(encoding="utf-8")
    for asset in ("/vendor/tabler.min.css", "/vendor/tabler-icons.min.css",
                  "/vendor/leaflet.css", "/vendor/nouislider.min.css"):
        assert asset in index, f"index.html no longer loads {asset}"
    assert "/vendor/leaflet.css" in display
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "/vendor/nipplejs.mjs" in app
    assert "/vendor/nouislider.mjs" in app
    assert "/vendor/leaflet.esm.js" in (WEB / "map.js").read_text(encoding="utf-8")
    assert (WEB / "vendor" / "THIRD-PARTY.md").is_file()
    assert "Tabler" in (WEB / "vendor" / "THIRD-PARTY.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("page", PAGES)
def test_pages_load_only_local_served_assets(page):
    text = (WEB / page).read_text(encoding="utf-8")
    for url in re.findall(r'(?:href|src)="([^"]+)"', text):
        if url.startswith("#"):
            continue                     # in-page fragment (skip link), not a network fetch
        assert url.startswith("/"), f"{page} loads a non-local asset: {url}"
        assert url in STATIC_FILES, f"{page} references an asset the gateway does not serve: {url}"


@pytest.mark.parametrize("page", PAGES)
def test_no_inline_style_or_script_under_the_csp(page):
    text = (WEB / page).read_text(encoding="utf-8")
    assert not re.search(r"\sstyle\s*=", text, re.IGNORECASE), f"{page} has an inline style attribute"
    assert "<style" not in text.lower(), f"{page} has an inline style block"
    assert not re.search(r"<script(?![^>]*\bsrc=)", text, re.IGNORECASE), f"{page} has an inline script"


def test_setup_installs_the_vendor_tree():
    """glob('web/*') does not recurse; without these entries the car serves no Bootstrap/Leaflet."""
    setup = (Path(__file__).resolve().parents[1] / "setup.py").read_text(encoding="utf-8")
    assert '"/web/vendor"' in setup
    for sub in ("fonts", "images", "licenses"):
        assert f'"/web/vendor/{sub}"' in setup


def test_theme_bootstrap_runs_before_stylesheets():
    """A tiny external script sets data-bs-theme before the first paint; inline scripts stay banned."""
    for page in PAGES:
        text = (WEB / page).read_text(encoding="utf-8")
        assert text.index("/theme-init.js") < text.index("/vendor/tabler.min.css"), page


def test_console_starts_on_the_pair_view():
    # The fixed lock-stop bar is hidden until a control session exists.
    assert 'data-view="pair"' in (WEB / "index.html").read_text(encoding="utf-8")


def test_quick_start_never_skips_the_physical_button():
    source = (WEB / "app.js").read_text(encoding="utf-8")
    block = re.search(r"\$\('quick-start'\)\.addEventListener\(.*?\n\}\);", source, re.S)
    assert block, "quick-start handler not found"
    body = block.group(0)
    assert "clearFaults" in body and "startManual" in body
    assert "pressStart" not in body, "the quick action must not press the on-car start button"
    assert 'id="car-start"' in (WEB / "index.html").read_text(encoding="utf-8")
