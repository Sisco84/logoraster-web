from pathlib import Path

def test_mobile_workspace_has_touch_first_layout_rules():
    css = Path("web/style.css").read_text(encoding="utf-8")
    assert "Mobile-first workspace pass" in css
    assert "@media(max-width:980px)" in css
    assert "@media(max-width:620px)" in css
    assert "grid-template-rows:54px auto minmax(0,1fr)" in css
    assert ".nc-library-modal{width:100%;height:100dvh" in css
    assert ".sim-toolbar{position:sticky" in css
    assert "min-height:42px" in css
    assert ".header-right #saveProjectTop{display:inline-flex" in css
