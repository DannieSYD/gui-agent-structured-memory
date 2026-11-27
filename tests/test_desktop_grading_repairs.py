"""Prove positive and negative grading behavior without a VM or model API."""
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

from PIL import Image, ImageChops, ImageOps
import pytest

from examples.desktop_eval import evaluate_components
from examples.desktop_grading_repairs import (
    GradingEvidenceError, docx_default_font, left_toolbox_removed, metric_repairs,
    mirrored_references, reference_contract_failures)


@pytest.mark.parametrize("toolbox,expected", [
    ('(session-info "toplevel" (factory-entry "gimp-toolbox-window") (open-on-exit))', 0),
    ('(session-info "toplevel" (factory-entry "gimp-toolbox-window"))', 1),
    ("", 1),
])
def test_closed_left_toolbox_satisfies_goal_even_with_right_dock_visible(tmp_path, toolbox, expected):
    path = tmp_path / "sessionrc"
    path.write_text('# GIMP sessionrc\n(hide-docks no) (single-window-mode no)\n'
                    '(session-info "toplevel" (factory-entry "gimp-dock-window") (open-on-exit))\n' + toolbox)
    assert left_toolbox_removed(path) == expected


@pytest.mark.parametrize("text", ["", "(hide-docks no", "(hide-docks no) (single-window-mode yes)"])
def test_missing_or_unsupported_docking_evidence_is_not_silently_credited(tmp_path, text):
    path = tmp_path / "sessionrc"
    path.write_text(text)
    with pytest.raises(GradingEvidenceError):
        left_toolbox_removed(path)


def test_mirror_reference_accounts_for_jpeg_encoding_without_accepting_original(tmp_path):
    image = Image.new("RGB", (64, 48))
    image.putdata([(x * 3, y * 5, (x + y) % 256) for y in range(48) for x in range(64)])
    source = tmp_path / "source.jpg"
    image.save(source, quality=95)
    with Image.open(source) as decoded:
        mirrored = ImageOps.mirror(decoded)
        actual = tmp_path / "export.jpg"
        mirrored.save(actual, quality=85, subsampling=2)
    expected, original = mirrored_references(actual, source, tmp_path / "refs")
    with Image.open(actual) as exported, Image.open(expected) as gold, Image.open(original) as native_reference:
        assert ImageChops.difference(exported, gold).getbbox() is None
        assert ImageChops.difference(ImageOps.mirror(exported), native_reference).getbbox() is None
        assert ImageChops.difference(Image.open(source), gold).getbbox() is not None


def make_document(path, defaults="Calibri", normal=None, body_font=None, styles="", theme=None):
    normal_font = f'<w:rPr><w:rFonts w:ascii="{normal}" w:hAnsi="{normal}"/></w:rPr>' if normal else ""
    default_fonts = f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{defaults}" w:hAnsi="{defaults}"/></w:rPr></w:rPrDefault></w:docDefaults>' if defaults else ""
    with ZipFile(path, "w") as archive:
        archive.writestr("word/styles.xml", '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' + default_fonts + '<w:style w:type="paragraph" w:styleId="Normal" w:default="1">' + normal_font + '</w:style>' + styles + '</w:styles>')
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:rPr>'
                         + f'<w:rFonts w:ascii="{body_font or "unset"}"/>'
                         + '</w:rPr><w:t>body text</w:t></w:r></w:p></w:body></w:document>')
        if theme:
            archive.writestr("word/theme/theme1.xml", theme)


@pytest.mark.parametrize("defaults,normal,expected", [
    ("Times New Roman", None, 1), ("Calibri", "Times New Roman", 1),
    ("Times New Roman", "Calibri", 0), ("Calibri", None, 0)])
def test_docx_default_font_uses_document_and_style_defaults(tmp_path, defaults, normal, expected):
    path = tmp_path / "result.docx"
    make_document(path, defaults, normal, body_font="Times New Roman")
    assert docx_default_font(path, {"font_name": "Times New Roman"}) == expected


def test_unknown_document_default_is_an_evidence_error(tmp_path):
    path = tmp_path / "result.docx"
    make_document(path, defaults=None)
    with pytest.raises(GradingEvidenceError, match="default font"):
        docx_default_font(path, {"font_name": "Times New Roman"})


def test_docx_style_inheritance_and_theme_font(tmp_path):
    path = tmp_path / "theme.docx"
    styles = ('<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:style w:type="paragraph" w:styleId="Normal" w:default="1"><w:basedOn w:val="Base"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Base"><w:rPr><w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/></w:rPr></w:style></w:styles>')
    theme = ('<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:themeElements>'
             '<a:fontScheme><a:minorFont><a:latin typeface="Times New Roman"/></a:minorFont></a:fontScheme>'
             '</a:themeElements></a:theme>')
    with ZipFile(path, "w") as archive:
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/theme/theme1.xml", theme)
    assert docx_default_font(path, {"font_name": "Times New Roman"}) == 1
    assert docx_default_font(path, {"font_name": "Calibri"}) == 0


def test_cyclic_style_inheritance_is_not_scored(tmp_path):
    path = tmp_path / "cyclic.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/styles.xml", '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:style w:type="paragraph" w:styleId="Normal" w:default="1"><w:basedOn w:val="Normal"/></w:style></w:styles>')
    with pytest.raises(GradingEvidenceError, match="Cyclic"):
        docx_default_font(path, {"font_name": "Times New Roman"})


def test_unrelated_tasks_do_not_receive_metric_overrides(tmp_path):
    assert metric_repairs("gimp/unrelated", {}, tmp_path) == {}


def test_gold_self_failure_is_detected_before_scoring_a_prediction(tmp_path):
    (tmp_path / "gold.png").write_bytes(b"fixture exists")
    task = {"id": "osexpert_gimp_gimp_T3", "evaluator": {
        "func": ["structure", "brightness", "contrast"],
        "expected": [{"dest": "gold.png"}] * 3}}
    failures = reference_contract_failures(task, tmp_path,
        {"structure": lambda *_: 1, "brightness": lambda *_: 0, "contrast": lambda *_: 0})
    assert failures == [{"function": "brightness", "gold_self_score": 0},
                        {"function": "contrast", "gold_self_score": 0}]


def test_repaired_metric_error_is_not_hidden_by_another_zero_and_state_is_restored(tmp_path):
    class Env:
        evaluator = {"func": ["wrong", "unsupported"], "conj": "and"}
        metric = [lambda: 0, lambda: 1]
        result_getter = expected_getter = metric_options = None

        def evaluate(self):
            return self.metric()

    def unsupported():
        raise GradingEvidenceError("ambiguous evidence")

    env = Env()
    original = env.metric
    with pytest.raises(RuntimeError, match="Grading evidence error"):
        evaluate_components(env, tmp_path, metric_overrides={"unsupported": unsupported}, strict_errors=True)
    assert env.metric is original
    assert json.loads((tmp_path / "grading_components.json").read_text())[0]["score"] == 0


def test_invalid_gold_stops_task_before_transport_is_constructed(tmp_path, monkeypatch):
    from examples.desktop_experiment import run_task
    image = io.BytesIO()
    screenshot = Image.new("RGB", (100, 60), "white")
    screenshot.paste("black", (0, 0, 50, 60))
    screenshot.save(image, format="PNG")
    (tmp_path / "gold.png").write_bytes(image.getvalue())
    task = {"id": "osexpert_gimp_gimp_T3", "instruction": "fixture", "evaluator": {
        "func": ["structure", "brightness"], "expected": [{"dest": "gold.png"}] * 2}}
    env = SimpleNamespace(cache_dir=tmp_path, evaluator=task["evaluator"], metric=[lambda *_: 1, lambda *_: 0],
                          reset=lambda **_: {"screenshot": image.getvalue()})
    monkeypatch.setattr("examples.desktop_experiment.ObservedTransport", lambda *_: pytest.fail("No API call is permitted"))
    result = run_task(env, task, "gimp/gimp_T3", "control", SimpleNamespace(repair_known_graders=True),
                      "fixture", {"development_tasks": [], "lessons": []}, tmp_path / "run")
    assert result["status"] == "setup_or_evaluation_error" and result["score"] is None
    assert "Published reference fails" in result["error"]
    assert result["grading_reference_failures"] == [{"function": "brightness", "gold_self_score": 0}]
