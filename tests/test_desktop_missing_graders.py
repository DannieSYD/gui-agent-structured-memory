"""Positive/negative artifact controls and opt-in wiring, without APIs or VMs."""
import ast
import copy
import json
from types import SimpleNamespace

from PIL import Image, ImageDraw
import pytest

from examples.desktop_eval import evaluate_components
from examples.desktop_grading_repairs import GradingEvidenceError, metric_repairs
from examples.desktop_missing_graders import (
    check_palette_only, check_rect_overlay_position_and_size, register_missing_graders)
from examples.desktop_recovery import prepare_task
from examples.osexpert import asset_references


@pytest.mark.parametrize("mode,expected", [("P", 1), ("RGB", 0), ("RGBA", 0), ("L", 0)])
def test_palette_grader_requires_indexed_storage_not_just_a_small_color_count(tmp_path, mode, expected):
    path = tmp_path / "result.png"
    Image.new(mode, (24, 24)).save(path)
    before = path.read_bytes()
    assert check_palette_only(path) == expected
    assert path.read_bytes() == before
    assert check_palette_only(None) == 0
    assert check_palette_only(tmp_path / "absent.png") == 0


@pytest.fixture
def overlay_inputs(tmp_path):
    background = Image.new("RGB", (480, 320))
    background.putdata([(x % 180, y % 170, (x + y) % 160) for y in range(320) for x in range(480)])
    overlay = Image.new("RGB", (800, 800), "white")
    drawing = ImageDraw.Draw(overlay)
    drawing.polygon([(20, 600), (300, 120), (620, 600)], fill="orange")
    background_path, overlay_path = tmp_path / "background.png", tmp_path / "overlay.png"
    background.save(background_path)
    overlay.save(overlay_path)
    return background, overlay, {"background_path": background_path, "overlay_path": overlay_path}


def composite(path, inputs, *, size=(160, 160), position=None, method=Image.Resampling.LANCZOS):
    background, overlay, options = inputs
    result = background.copy()
    result.paste(overlay.resize(size, method), position or (background.width - size[0], 0))
    result.save(path)
    return result


@pytest.mark.parametrize("method", list(Image.Resampling))
def test_correct_corner_composite_accepts_common_resize_algorithms(tmp_path, overlay_inputs, method):
    # BOX/HAMMING are not target templates but this simple shape should remain close.
    path = tmp_path / "correct.png"
    composite(path, overlay_inputs, method=method)
    assert check_rect_overlay_position_and_size(path, **overlay_inputs[2]) == 1


@pytest.mark.parametrize("size,position", [
    ((160, 160), (0, 0)), ((160, 160), (320, 160)),
    ((80, 80), None), ((164, 160), None), ((160, 164), None),
    ((160, 160), (316, 0)), ((160, 160), (320, 4))])
def test_wrong_corner_size_and_outside_tolerance_fail(tmp_path, overlay_inputs, size, position):
    path = tmp_path / "wrong.png"
    composite(path, overlay_inputs, size=size, position=position)
    assert check_rect_overlay_position_and_size(path, **overlay_inputs[2]) == 0


@pytest.mark.parametrize("size,position", [((157, 163), (320, 3)), ((163, 157), (317, 0))])
def test_documented_three_pixel_tolerance(tmp_path, overlay_inputs, size, position):
    path = tmp_path / "tolerated.png"
    composite(path, overlay_inputs, size=size, position=position)
    assert check_rect_overlay_position_and_size(path, **overlay_inputs[2]) == 1


@pytest.mark.parametrize("change", ["none", "different_top", "background_edit", "transparent", "canvas"])
def test_missing_overlay_wrong_content_and_background_damage_fail(tmp_path, overlay_inputs, change):
    path = tmp_path / "negative.png"
    result = composite(path, overlay_inputs)
    if change == "none":
        result = overlay_inputs[0]
    elif change == "different_top":
        result.paste("white", (320, 0, 480, 160))
    elif change == "background_edit":
        result.putpixel((0, 319), (255, 0, 255))
    elif change == "transparent":
        result = result.convert("RGBA")
        result.putpixel((0, 319), (0, 0, 0, 0))
    else:
        result = result.resize((240, 160))
    result.save(path)
    assert check_rect_overlay_position_and_size(path, **overlay_inputs[2]) == 0


def test_missing_context_and_missing_export_are_evidence_errors(tmp_path, overlay_inputs):
    with pytest.raises(GradingEvidenceError, match="frozen"):
        check_rect_overlay_position_and_size("fixture.png")
    for result in [None, tmp_path / "absent.png"]:
        evidence = tmp_path / "missing-evidence.json"
        with pytest.raises(GradingEvidenceError, match="no valid model score"):
            check_rect_overlay_position_and_size(result, evidence_path=evidence, **overlay_inputs[2])
        report = json.loads(evidence.read_text())
        assert report["score"] is None and report["evidence_error"]


def test_missing_export_propagates_through_strict_list_grading(tmp_path, overlay_inputs):
    class Env:
        evaluator = {"func": ["check_rect_overlay_position_and_size"], "postconfig": []}
        metric = [lambda *_: pytest.fail("Native fallback must not run")]
        result_getter = expected_getter = metric_options = [None]

        def evaluate(self):
            return self.metric(None, **overlay_inputs[2])

    env = Env()
    original = env.metric
    with pytest.raises(RuntimeError, match="Grading evidence error.*no valid model score"):
        evaluate_components(env, tmp_path,
            metric_overrides={"check_rect_overlay_position_and_size": check_rect_overlay_position_and_size},
            strict_errors=True)
    assert env.metric is original
    record = json.loads((tmp_path / "grading_components.json").read_text())[0]
    assert "score" not in record and "GradingEvidenceError" in record["error"]


def test_evidence_records_policy_and_detected_bbox(tmp_path, overlay_inputs):
    path, evidence = tmp_path / "correct.png", tmp_path / "evidence.json"
    composite(path, overlay_inputs)
    assert check_rect_overlay_position_and_size(path, evidence_path=evidence, **overlay_inputs[2]) == 1
    report = json.loads(evidence.read_text())
    assert report["changed_bbox"] == [320, 0, 480, 160]
    assert report["policy"]["corner_tolerance_pixels"] == 3
    assert "editable layers are not verified" in report["scope"]


def task_fixture(number):
    target = "leftside_textbox.png" if number == 5 else "revise_dog_with_background.png"
    typed = "leftside_textbox" if number == 5 else "edited_darker"
    functions = ["check_palette_only", "check_textbox_on_leftside"] if number == 5 else ["check_rect_overlay_position_and_size"]
    return {"id": f"osexpert_gimp_gimp_T{number}", "instruction": "fixture", "config": [], "evaluator": {
        "func": functions, "result": [{"type": "vm_file", "dest": target}] * len(functions),
        "postconfig": [{"type": "execute", "parameters": {"command": ["python3", "-c",
                          f'import pyautogui; pyautogui.write("{typed}");pyautogui.press("enter")']}}]}}


@pytest.mark.parametrize("number", [5, 6])
def test_missing_graders_and_export_path_are_repaired_only_when_opted_in(number):
    task = task_fixture(number)
    original = copy.deepcopy(task)
    native = {"check_textbox_on_leftside"}
    blocked, _ = prepare_task(task, native)
    assert blocked["_preflight_errors"]
    fixed, changes = prepare_task(task, native, repair_missing_graders=True)
    assert not fixed["_preflight_errors"]
    assert fixed["instruction"] == original["instruction"]
    assert fixed["evaluator"]["func"] == original["evaluator"]["func"]
    assert task == original and len(changes) == 1
    script = fixed["evaluator"]["postconfig"][0]["parameters"]["command"][2]
    statements = ast.parse(script).body
    calls = [node.value for node in statements if isinstance(node, ast.Expr)]
    assert calls[0].func.attr == "hotkey" and [arg.value for arg in calls[0].args] == ["ctrl", "a"]
    assert calls[1].args[0].value == "/home/user/Desktop/" + fixed["evaluator"]["result"][0]["dest"]


def test_unknown_export_contract_is_not_silently_modified():
    task = task_fixture(6)
    task["evaluator"]["postconfig"] = []
    with pytest.raises(GradingEvidenceError, match="Unexpected export"):
        prepare_task(task, set(), repair_missing_graders=True)


def test_registration_does_not_replace_existing_native_metrics():
    native = object()
    registry = SimpleNamespace(check_palette_only=native)
    register_missing_graders(registry)
    assert registry.check_palette_only is native
    with pytest.raises(GradingEvidenceError):
        registry.check_rect_overlay_position_and_size(None)


def test_t6_wrapper_reaches_list_evaluator_and_records_separate_provenance(tmp_path, overlay_inputs):
    task = task_fixture(6)
    task["config"] = [{"type": "download", "parameters": {"files": [
        {"url": "https://fixture.invalid/dog_with_background.png", "path": "/home/user/Desktop/dog_with_background.png"},
        {"url": "https://fixture.invalid/Triangle_On_The_Side.png", "path": "/home/user/Desktop/Triangle_On_The_Side.png"}]}}]
    assets = asset_references(task)
    for asset, source in zip(assets, overlay_inputs[:2]):
        source.save(tmp_path / asset["cache_name"])
    path = tmp_path / "correct.png"
    composite(path, overlay_inputs)
    overrides = metric_repairs("gimp/gimp_T6", {}, tmp_path / "derived", task=task, cache=tmp_path)

    class Env:
        evaluator = task["evaluator"]
        metric = [lambda *_: pytest.fail("Unrepaired T6 must not run")]
        result_getter = expected_getter = metric_options = [None]

        def evaluate(self):
            return self.metric(path, "unused-bad-gold.png")

    env = Env()
    native = env.metric
    assert evaluate_components(env, tmp_path, metric_overrides=overrides, strict_errors=True) == 1
    assert env.metric is native
    component = json.loads((tmp_path / "grading_components.json").read_text())[0]
    assert component["repair"] == "osexpert-goal-compat-v2/check_rect_overlay_position_and_size"
    assert (tmp_path / "derived/overlay_evidence.json").is_file()
