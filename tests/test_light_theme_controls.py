from pathlib import Path


def test_light_theme_inactive_controls_have_visible_surface_and_text():
    css = (Path(__file__).parents[1] / "web" / "ui-aether.css").read_text(encoding="utf-8")
    assert 'body[data-theme="aula"] .trajectory-view-btn:not(.active)' in css
    assert 'body[data-theme="aula"] .sim-tab:not(.active)' in css
    assert 'body[data-theme="aula"] .angle-pills button:not(.selected)' in css
    assert 'background:#f0f4f8!important' in css
    assert 'border:1px solid #b8c8d7!important' in css
    assert 'color:#29465e!important' in css
    assert 'outline:2px solid #087f85' in css



def test_light_theme_preview_switches_show_distinct_checked_and_unchecked_states():
    root = Path(__file__).parents[1]
    css = (root / "web" / "ui-aether.css").read_text(encoding="utf-8")
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    aether = (root / "web" / "ui-aether.js").read_text(encoding="utf-8")

    assert 'id="vKeepRatio"' in html
    assert 'id="vCrop"' in html
    assert "input.classList.add('aether-switch-input')" in aether
    assert 'body[data-theme="aula"] .toggle-line input.aether-switch-input:checked' in css
    assert 'background:#078b87!important' in css
    assert 'background:#dce4ec!important' in css
    assert 'border-color:#075e61!important' in css
    assert 'box-shadow:0 1px 3px rgba(0,35,35,.30)!important' in css
    assert 'outline:3px solid #087f85!important' in css
    assert 'ui-aether.css?v=usage-panel-1' in html


def test_light_theme_navigation_has_high_contrast_idle_and_current_states():
    css = (Path(__file__).parents[1] / "web" / "ui-aether.css").read_text(encoding="utf-8")
    assert 'body[data-theme="aula"] .sidebar .nav-item:not(.active)' in css
    assert 'body[data-theme="aula"] .aether-bottom-nav .aether-bottom-item:not(.active)' in css
    assert 'background:#fff!important' in css
    assert 'border:1px solid #8da3b6!important' in css
    assert 'background:#075b60!important' in css
    assert 'inset 4px 0 #f3c45f' in css
    assert 'outline:3px solid #075e9a!important' in css
