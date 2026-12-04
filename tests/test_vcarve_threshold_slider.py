"""Regression tests for the V-Carve threshold slider."""
from pathlib import Path


def test_vcarve_threshold_is_a_live_slider_with_numeric_feedback():
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    app = (root / "web" / "app.js").read_text(encoding="utf-8")
    css = (root / "web" / "style.css").read_text(encoding="utf-8")

    assert 'type="range" id="vThreshold" value="128" min="0" max="255" step="1"' in html
    assert 'id="vThresholdValue" for="vThreshold">128</output>' in html
    assert "vThresholdValue').textContent=$('vThreshold').value" in app
    assert "scheduleVDepthPreview()" in app
    assert "$('vThresholdValue').textContent=$('vThreshold').value" in app
    assert ".threshold-range::-webkit-slider-thumb" in css
    assert ".threshold-range::-moz-range-thumb" in css
