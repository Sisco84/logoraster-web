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
