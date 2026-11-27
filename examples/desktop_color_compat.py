"""Versioned ICC-aware T6 compatibility diagnostic; native results stay intact."""
import hashlib
import io
import json
from pathlib import Path

from PIL import Image, ImageCms

from examples.desktop_grading_repairs import GradingEvidenceError
from examples.desktop_missing_graders import check_rect_overlay_position_and_size


PROTOCOL = "osexpert-goal-compat-v3-color-managed"


def profile(image):
    data = image.info.get("icc_profile")
    try:
        parsed = ImageCms.ImageCmsProfile(io.BytesIO(data)) if data else ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
    except (OSError, ValueError) as error:
        raise GradingEvidenceError("Invalid embedded ICC profile") from error
    return parsed, data


def convert(image, source_profile, target_profile):
    """Preserve alpha; use fixed relative colorimetric rendering, never fit colors."""
    alpha = image.convert("RGBA").getchannel("A")
    converted = ImageCms.profileToProfile(image.convert("RGB"), source_profile, target_profile,
                                         renderingIntent=1, outputMode="RGB")
    converted.putalpha(alpha)
    return converted


def check_color_managed_overlay(result_path, *, background_path, overlay_path, directory,
                                 base_metric=check_rect_overlay_position_and_size):
    """Apply the unchanged geometry/error limits in the background's ICC space.

    References may have different embedded ICC profiles. Equal encoded RGB
    triples in two profiles do not necessarily represent the same color.
    No reference answer or model action is changed, and no tolerance is widened.
    Source: https://pillow.readthedocs.io/en/stable/reference/ImageCms.html
    """
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    result_path, background_path, overlay_path = map(Path, (result_path, background_path, overlay_path))
    before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in [result_path, background_path, overlay_path]}
    with Image.open(background_path) as background, Image.open(overlay_path) as overlay, Image.open(result_path) as result:
        target, target_bytes = profile(background)
        overlay_profile, overlay_bytes = profile(overlay)
        result_profile, result_bytes = profile(result)
        references = {"target_space": "frozen original background ICC; sRGB only when untagged",
                      "rendering_intent": "relative colorimetric (1)",
                      "background_profile": ImageCms.getProfileDescription(target).strip(),
                      "overlay_profile": ImageCms.getProfileDescription(overlay_profile).strip(),
                      "result_profile": ImageCms.getProfileDescription(result_profile).strip(),
                      "profile_sha256": {"background": hashlib.sha256(target_bytes).hexdigest() if target_bytes else None,
                                         "overlay": hashlib.sha256(overlay_bytes).hexdigest() if overlay_bytes else None,
                                         "result": hashlib.sha256(result_bytes).hexdigest() if result_bytes else None},
                      "untagged_policy": "assume sRGB", "numeric_tolerances_changed": False}
        reference_overlay = overlay_path
        if overlay_bytes != target_bytes:
            reference_overlay = directory / "derived-overlay-in-background-profile.png"
            convert(overlay, overlay_profile, target).save(reference_overlay, "PNG", icc_profile=target.tobytes())
        comparison_result = result_path
        if result_bytes != target_bytes:
            comparison_result = directory / "result-color-normalized-for-comparison.png"
            convert(result, result_profile, target).save(comparison_result, "PNG", icc_profile=target.tobytes())
        references.update(overlay_conversion_applied=reference_overlay != overlay_path,
                          result_conversion_applied=comparison_result != result_path)
    evidence = directory / "evidence.json"
    score = base_metric(comparison_result, background_path=background_path,
                        overlay_path=reference_overlay, evidence_path=evidence)
    report = json.loads(evidence.read_text())
    hashes = {role: before[str(path)] for role, path in
              [("result", result_path), ("background", background_path), ("overlay", overlay_path)]}
    report.update(protocol=PROTOCOL, color_management=references, source_sha256=hashes,
                  result_file_unchanged=True, scope="local flattened visual compatibility only; not fresh inference or native grading")
    for path, sha in before.items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == sha
    evidence.write_text(json.dumps(report, indent=2))
    return float(score)
