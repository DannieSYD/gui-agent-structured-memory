"""Explicit, offline-only graders for the two blocked OSExpert GIMP tasks.

T5 follows the author's supplemental palette-only definition. T6 is a local
goal-compatible repair, not the defective supplemental/reference contract.
"""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from examples.desktop_grading_repairs import GradingEvidenceError


PROTOCOL = "osexpert-goal-compat-v2"
SUPPLEMENT_URL = "https://github.com/user-attachments/files/30027018/expert_evaluators_lh_us.py"
SUPPLEMENT_SHA256 = "cbcc1c4b4ae5668598bb939c1911acea260d032d93e72e0b648d94745cdeb94e"
MISSING_METRICS = {"check_palette_only", "check_rect_overlay_position_and_size"}
OVERLAY_POLICY = {"target_size": 160, "size_tolerance_pixels": 3,
                  "corner_tolerance_pixels": 3, "background_channel_tolerance": 2,
                  "overlay_mean_absolute_error_max": 2.0,
                  "overlay_channel_tolerance": 16, "overlay_matching_fraction_min": 0.99}


def check_palette_only(src_path, tgt_path=None):
    """Match the author's rule: P mode, without a structural-similarity check."""
    if not src_path or not Path(src_path).is_file():
        return 0.0
    with Image.open(src_path) as image:
        image.load()
        return float(image.mode == "P")


check_palette_only.grading_repair_id = "osexpert-author-supplement-v1/check_palette_only"


def check_rect_overlay_position_and_size(result_path, expected_path=None, *,
                                         background_path=None, overlay_path=None,
                                         evidence_path=None):
    """Check the visible PNG outcome against inputs, with explicit tolerances.

    The released gold depicts the opposite corner and includes screenshot
    artifacts. It is deliberately not used as the target. Flattened output
    cannot establish editable layer structure; this metric claims only the
    visible composite outcome, as the task's PNG getter permits.
    """
    if not background_path or not overlay_path:
        raise GradingEvidenceError("T6 requires the frozen background and overlay inputs")
    report = {"protocol": PROTOCOL, "policy": OVERLAY_POLICY, "score": 0.0,
              "reference": "original task inputs; released gold is inconsistent with instruction",
              "scope": "flattened visual outcome; editable layers are not verified"}

    def write_evidence():
        if evidence_path:
            Path(evidence_path).parent.mkdir(parents=True, exist_ok=True)
            Path(evidence_path).write_text(json.dumps(report, indent=2))

    def finish(reason, score=0.0):
        report.update(reason=reason, score=float(score))
        write_evidence()
        return float(score)

    if not result_path or not Path(result_path).is_file():
        report.update(reason="missing exported result", score=None, evidence_error=True)
        write_evidence()
        raise GradingEvidenceError("T6 exported PNG is missing; no valid model score")
    with Image.open(background_path) as source, Image.open(overlay_path) as top:
        background = source.convert("RGBA")
        overlay = top.convert("RGBA")
    if background.getchannel("A").getextrema() != (255, 255) or overlay.getchannel("A").getextrema() != (255, 255):
        raise GradingEvidenceError("T6 input contract requires the released opaque images")
    with Image.open(result_path) as image:
        if image.format != "PNG" or image.size != background.size:
            return finish("result must be a PNG with the original background dimensions")
        actual = image.convert("RGBA")
    original = np.asarray(background, dtype=np.int16)
    pixels = np.asarray(actual, dtype=np.int16)
    changed = np.any(np.abs(pixels - original) > OVERLAY_POLICY["background_channel_tolerance"], axis=2)
    bbox = Image.fromarray(changed).getbbox()
    if bbox is None:
        return finish("background unchanged; overlay missing or hidden")
    left, top, right, bottom = bbox
    width, height = right - left, bottom - top
    report.update(changed_bbox=list(bbox), detected_size=[width, height],
                  corner_offset=[background.width - right, top])
    target, tolerance = OVERLAY_POLICY["target_size"], OVERLAY_POLICY["size_tolerance_pixels"]
    if abs(width - target) > tolerance or abs(height - target) > tolerance:
        return finish("overlay size or background preservation failed")
    corner = OVERLAY_POLICY["corner_tolerance_pixels"]
    if background.width - right > corner or top > corner:
        return finish("overlay is not at the upper-right corner")
    patch = pixels[top:bottom, left:right]
    comparisons = []
    for method in (Image.Resampling.NEAREST, Image.Resampling.BILINEAR,
                   Image.Resampling.BICUBIC, Image.Resampling.LANCZOS):
        reference = np.asarray(overlay.resize((width, height), method), dtype=np.int16)
        error = np.abs(patch - reference)
        comparisons.append({"resampler": method.name,
                            "mean_absolute_error": float(error.mean()),
                            "matching_fraction": float(np.mean(np.all(
                                error <= OVERLAY_POLICY["overlay_channel_tolerance"], axis=2)))})
    report["template_comparisons"] = comparisons
    matches = any(item["mean_absolute_error"] <= OVERLAY_POLICY["overlay_mean_absolute_error_max"]
                  and item["matching_fraction"] >= OVERLAY_POLICY["overlay_matching_fraction_min"]
                  for item in comparisons)
    return finish("visible composite matches task goal" if matches else "overlay content differs from the input", matches)


check_rect_overlay_position_and_size.grading_repair_id = PROTOCOL + "/check_rect_overlay_position_and_size"


def register_missing_graders(registry):
    """Register fallbacks in this runner process only, before DesktopEnv.reset.

    T6 still requires its task-bound input wrapper from metric_repairs. Calling
    the registered function without that context raises an evidence error.
    """
    for function in (check_palette_only, check_rect_overlay_position_and_size):
        if not hasattr(registry, function.__name__):
            setattr(registry, function.__name__, function)


def task_metric_repairs(task_name, task, cache, directory):
    if task_name == "gimp/gimp_T5":
        return {"check_palette_only": check_palette_only}
    if task_name != "gimp/gimp_T6":
        return {}
    from examples.osexpert import asset_references
    inputs = {Path(asset["url"]).name: Path(cache) / asset["cache_name"]
              for asset in asset_references(task) if asset["role"] == "input"}
    background = inputs.get("dog_with_background.png")
    overlay = inputs.get("Triangle_On_The_Side.png")
    if not background or not overlay or not background.is_file() or not overlay.is_file():
        raise GradingEvidenceError("Missing frozen T6 inputs")

    def metric(result_path, expected_path=None, **options):
        return check_rect_overlay_position_and_size(
            result_path, expected_path, background_path=background, overlay_path=overlay,
            evidence_path=Path(directory) / "overlay_evidence.json", **options)

    metric.grading_repair_id = check_rect_overlay_position_and_size.grading_repair_id
    return {"check_rect_overlay_position_and_size": metric}


def repair_export_path(task):
    """Repair only the two known postconfig filename literals on a copied task."""
    targets = {"osexpert_gimp_gimp_T5": ("leftside_textbox", "/home/user/Desktop/leftside_textbox.png"),
               "osexpert_gimp_gimp_T6": ("edited_darker", "/home/user/Desktop/revise_dog_with_background.png")}
    if task.get("id") not in targets:
        return []
    old, target = targets[task["id"]]
    matches = []
    for index, step in enumerate(task["evaluator"].get("postconfig", [])):
        command = step.get("parameters", {}).get("command", [])
        needle = f'pyautogui.write("{old}")'
        if len(command) == 3 and command[:2] == ["python3", "-c"] and needle in command[2]:
            command[2] = command[2].replace(needle, 'pyautogui.hotkey("ctrl", "a");'
                                          + f'pyautogui.write("{target}")')
            matches.append({"field": f"evaluator.postconfig[{index}].command",
                            "before_filename": old, "after_filename": target,
                            "reason": "select full export filename and match the result getter"})
    if len(matches) != 1:
        raise GradingEvidenceError("Unexpected export postconfig; refusing an unverified repair")
    return matches
