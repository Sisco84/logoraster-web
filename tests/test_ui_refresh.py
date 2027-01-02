"""Readable type and the single next step of the refreshed interface."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def test_no_text_below_eleven_pixels():
    for sheet in WEB.glob("*.css"):
        css = sheet.read_text(encoding="utf-8")
        sizes = re.findall(r"font(?:-size)?:\s*(?:(?:normal|italic|bold|\d{3})\s+)*(\d+(?:\.\d+)?)px", css)
        assert not [s for s in sizes if 0 < float(s) < 11], sheet.name


def test_header_shows_the_tool_used_by_the_active_cam_mode():
    js = (WEB / "focus-workspace.js").read_text(encoding="utf-8")
    assert "value('vAngle')" in js and "value('zDiameter')" in js


def test_generate_asks_for_an_image_when_there_is_none():
    js = (WEB / "focus-workspace.js").read_text(encoding="utf-8")
    assert "guideEmptyState(v, 'v');" in js and "guideEmptyState(z, 'z');" in js


def test_refresh_sheet_is_loaded_last():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert re.findall(r'href="/assets/([\w-]+\.css)', html)[-1] == "ui-refresh.css"
