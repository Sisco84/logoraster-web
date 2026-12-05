from pathlib import Path


def test_practical_iso_tutorial_tab_is_registered_and_loaded():
    html = Path("web/index.html").read_text(encoding="utf-8")
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    tutorials = Path("web/nc-tutorials.js").read_text(encoding="utf-8")

    assert 'data-nc-library-tab="tutorials"' in html
    assert 'id="ncTutorialsPane"' in html
    assert 'id="ncTutorialList"' in html
    assert 'id="ncTutorialDetail"' in html
    assert 'id="ncTutorialProgressBar"' in html
    assert '<script src="/assets/nc-tutorials.js"></script>' in html
    assert "window.LogoRasterNCTutorials?.open()" in library
    assert "window.LogoRasterNCTutorials" in tutorials


def test_tutorial_examples_cover_the_first_practical_three_axis_milling_topics():
    tutorials = Path("web/nc-tutorials.js").read_text(encoding="utf-8")

    for term in ("G21 G17 G90 G94", "G1 X40 Y0", "G91", "G3 X-10 Y0 I-10 J0",
                 "G81 Z-5 R2", "G83 X10 Y30 Z-12 R2 Q2", "G80", "G98", "G99", "G18", "G19", "I5 K0", "J5 K0"):
        assert term in tutorials

    assert "Comprobar" in tutorials or "Qué debes comprobar" in tutorials
    assert "Cargar programa en NC Studio" in tutorials
    assert "localStorage" in tutorials


def test_tutorial_program_loading_requires_confirmation_and_preserves_a_manual_load_path():
    tutorials = Path("web/nc-tutorials.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")

    assert "window.confirm(" in tutorials
    assert "window.LogoRasterApp?.loadProgram" in tutorials
    assert "loadProgram:(program,name='tutorial.nc')" in app
    assert "openNcText(value,name,null,false)" in app



def test_tutorial_catalogue_contains_a_complete_three_plane_arc_practice():
    tutorials = Path("web/nc-tutorials.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "Arcos en los tres planos" in tutorials
    assert "G17 · XY" in tutorials
    assert "G18 · XZ" in tutorials
    assert "G19 · YZ" in tutorials
    assert "0 de 6 lecciones completadas" in html
