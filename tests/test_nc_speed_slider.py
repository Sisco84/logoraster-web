from pathlib import Path


def test_nc_studio_uses_a_continuous_playback_speed_control():
    html = Path("web/index.html").read_text(encoding="utf-8")
    js = Path("web/app.js").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert 'id="ncSpeed" type="range" min="0.25" max="4" step="0.05" value="1"' in html
    assert 'id="ncSpeedValue"' in html
    assert "ncSpeedValue" in js
    assert "speed.toFixed(2)+'×'" in js
    assert ".speed-select input[type=range]" in css
    assert ".speed-select output" in css
