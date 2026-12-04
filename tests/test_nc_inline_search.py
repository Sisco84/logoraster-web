from pathlib import Path


def test_nc_editor_uses_inline_search_instead_of_prompt():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "function updateNcSearch()" in app
    assert "function selectNcSearchMatch(direction=1)" in app
    assert "prompt('Buscar en el programa NC')" not in app
    assert 'id="ncInlineSearch"' in html
    assert 'id="ncSearchInput"' in html
    assert 'id="ncSearchCount"' in html


def test_nc_search_can_navigate_forward_backward_and_wrap_around():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "while((index=haystack.indexOf(needle,from))!==-1)" in app
    assert "from=index+Math.max(1,needle.length)" in app
    assert "(ncSearchIndex+direction+ncSearchMatches.length)%ncSearchMatches.length" in app
    assert "ncSearchNext" in app
    assert "ncSearchPrev" in app
    assert "e.shiftKey?-1:1" in app
    assert "0 coincidencias" in app


def test_nc_search_keeps_match_positions_updated_when_program_changes():
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "function refreshNcSearchAfterEdit()" in app
    assert "refreshNcSearchAfterEdit();updateCursorReadout()" in app
    assert "toLocaleLowerCase()" in app
    assert "t.setSelectionRange(start,end)" in app
    assert "refreshEditorDecorations()" in app


def test_nc_search_is_accessible_on_mobile_and_supports_keyboard_close():
    app = Path("web/app.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "aria-expanded" in html
    assert "aria-live" in html
    assert "e.key==='Escape'" in app
    assert "@media(max-width:720px)" in css
    assert ".nc-inline-search" in css
