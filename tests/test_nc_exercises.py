from pathlib import Path


def test_nc_studio_has_interactive_self_checking_exercises():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")
    css = Path("web/style.css").read_text(encoding="utf-8")

    assert "const exercises=[" in library
    assert "function renderExercise()" in library
    assert "Comprobar respuesta" in library
    assert "completedExercises.add(exerciseIndex)" in library
    assert "exerciseScore=completedExercises.size" in library
    assert 'data-nc-library-tab="exercises"' in html
    assert 'id="ncExercisesPane"' in html
    assert 'id="ncExerciseCard"' in html
    assert 'id="ncExerciseProgress"' in html
    assert ".nc-exercise-option" in css


def test_learning_exercises_include_supported_and_unsupported_topics():
    library = Path("web/nc-library.js").read_text(encoding="utf-8")

    for term in ("Movimiento lineal", "Coordenadas absolutas e incrementales",
                 "Arcos en el plano XY", "Ciclo de taladrado G83", "Desplazamiento lógico G92",
                 "G83", "G92.1", "insertSnippet"):
        assert term in library


def test_classroom_submissions_send_cam_artifacts_and_allow_opening_immutable_versions():
    account = Path("web/account.js").read_text(encoding="utf-8")
    app = Path("web/app.js").read_text(encoding="utf-8")
    assert "const artifact = await app.exportProject()" in account
    assert "source_image_base64: artifact.source_image_base64 || null" in account
    assert "snapshot: artifact.snapshot || null" in account
    assert "data-submission-artifact" in account
    assert "/artifact?version=" in account
    assert "read_only_copy: True" in Path("accounts.py").read_text(encoding="utf-8")
    assert "title:state.currentProjectTitle" in app
