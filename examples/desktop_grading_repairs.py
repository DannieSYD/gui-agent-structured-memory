"""Opt-in, task-scoped grading repairs; never overwrite native run scores."""
import io
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image, ImageOps, JpegImagePlugin


class GradingEvidenceError(RuntimeError):
    """The available artifact cannot support a trustworthy repaired score."""


def _sexpressions(text):
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+',
                        re.sub(r"(?m)^\s*#.*$", "", text))
    root, stack = [], []
    for token in tokens:
        if token == "(":
            child = []
            (stack[-1] if stack else root).append(child)
            stack.append(child)
        elif token == ")":
            if not stack:
                raise GradingEvidenceError("Unbalanced GIMP session configuration")
            stack.pop()
        else:
            if not stack:
                raise GradingEvidenceError("Unexpected GIMP session token")
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    if stack or not root:
        raise GradingEvidenceError("Incomplete GIMP session configuration")
    return root


def left_toolbox_removed(path):
    """Recognize a closed multi-window toolbox, not only global Hide Docks."""
    if not path:
        return 0.0
    forms = _sexpressions(Path(path).read_text())
    fields = {form[0]: form[1:] for form in forms if form}
    if fields.get("hide-docks") == ["yes"]:
        return 1.0
    if fields.get("single-window-mode") != ["no"] or fields.get("hide-docks") != ["no"]:
        raise GradingEvidenceError("Need explicit multi-window session evidence or global Hide Docks")
    windows = [form for form in forms if form and form[0] == "session-info"]
    if not windows or not any(["open-on-exit"] in window for window in windows):
        raise GradingEvidenceError("No saved open GIMP windows in session configuration")
    toolbox = [window for window in windows if ["factory-entry", "gimp-toolbox-window"] in window]
    return float(not any(["open-on-exit"] in window for window in toolbox))


def mirrored_references(result, original, directory):
    """Align orientation and JPEG encoding without relaxing native thresholds."""
    if not result or not Path(result).is_file():
        return None
    if not original or not Path(original).is_file():
        raise GradingEvidenceError("Missing original image for mirror grading")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with Image.open(result) as actual, Image.open(original) as source:
        if actual.size != source.size:
            return None
        expected = ImageOps.mirror(source.convert("RGB"))
        if actual.format == "JPEG":
            buffer = io.BytesIO()
            expected.save(buffer, "JPEG", qtables=actual.quantization,
                          subsampling=JpegImagePlugin.get_sampling(actual))
            buffer.seek(0)
            expected = Image.open(buffer).convert("RGB")
        mirrored = directory / "expected_mirrored.png"
        reference = directory / "expected_for_native_mirror.png"
        expected.save(mirrored)
        ImageOps.mirror(expected).save(reference)
    return str(mirrored), str(reference)


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def document_default_fonts(path):
    """Resolve Western document defaults and the default paragraph style chain."""
    with ZipFile(path) as archive:
        styles = ET.fromstring(archive.read("word/styles.xml"))
        theme = ET.fromstring(archive.read("word/theme/theme1.xml")) if "word/theme/theme1.xml" in archive.namelist() else None
    by_id = {style.get(W + "styleId"): style for style in styles.findall(W + "style")}
    defaults = [style for style in by_id.values() if style.get(W + "type") == "paragraph"
                and style.get(W + "default") in {"1", "true", "on"}]
    if len(defaults) > 1:
        raise GradingEvidenceError("Multiple default paragraph styles")
    current = defaults[0] if defaults else by_id.get("Normal")
    chain, visited = [], set()
    while current is not None:
        identifier = current.get(W + "styleId")
        if identifier in visited:
            raise GradingEvidenceError("Cyclic default style inheritance")
        visited.add(identifier)
        chain.append(current.find(f"{W}rPr/{W}rFonts"))
        parent = current.find(W + "basedOn")
        if parent is None:
            break
        if parent.get(W + "val") not in by_id:
            raise GradingEvidenceError("Missing inherited paragraph style")
        current = by_id[parent.get(W + "val")]
    layers = [styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}rFonts"), *reversed(chain)]
    fonts = {}
    for layer in layers:
        if layer is None:
            continue
        for script in ["ascii", "hAnsi"]:
            themed = layer.get(W + script + "Theme")
            direct = layer.get(W + script)
            if themed:
                family = "majorFont" if themed.startswith("major") else "minorFont" if themed.startswith("minor") else None
                element = theme.find(f".//{A}fontScheme/{A}{family}/{A}latin") if theme is not None and family else None
                if element is None or not element.get("typeface"):
                    raise GradingEvidenceError("Unresolved document theme font")
                fonts[script] = element.get("typeface")
            elif direct:
                fonts[script] = direct
    if not fonts.get("ascii"):
        raise GradingEvidenceError("Document has no explicit or resolvable Western default font")
    return fonts


def docx_default_font(path, rules):
    if not path:
        return 0.0
    fonts = document_default_fonts(path)
    expected = rules["font_name"].casefold()
    return float(all(value.casefold() == expected for value in fonts.values()))


def metric_repairs(task_name, native_metrics, directory, *, task=None, cache=None):
    """Return overrides only for released tasks with independently proved defects."""
    result = {}
    if task_name == "gimp/gimp_T1":
        native = native_metrics["check_config_status"]

        def config_metric(path, rule, **options):
            if rule.get("key") == "hide-docks" and rule.get("value") == "yes":
                return left_toolbox_removed(path)
            return native(path, rule, **options)

        result["check_config_status"] = config_metric
    elif task_name == "gimp/gimp_T4":
        def exported(result_path, original, **options):
            refs = mirrored_references(result_path, original, directory)
            return native_metrics["check_file_exists_and_structure_sim"](result_path, refs[0], **options) if refs else 0.0

        def mirrored(result_path, original, **options):
            refs = mirrored_references(result_path, original, directory)
            return native_metrics["check_image_mirror"](result_path, refs[1], **options) if refs else 0.0

        result.update(check_file_exists_and_structure_sim=exported, check_image_mirror=mirrored)
    elif task_name == "libreoffice_writer/libreoffice_writer_T3":
        result["find_default_font"] = docx_default_font
    for name, function in result.items():
        # Store provenance on the wrapper, not on native vendor functions.
        function.grading_repair_id = "osexpert-goal-compat-v1/" + name
    if task_name in {"gimp/gimp_T5", "gimp/gimp_T6"}:
        from examples.desktop_missing_graders import task_metric_repairs
        result.update(task_metric_repairs(task_name, task, cache, directory))
    return result


def reference_contract_failures(task, cache, native_metrics):
    """Reject composite color metrics whose published gold fails itself."""
    if task.get("id") != "osexpert_gimp_gimp_T3":
        return []
    failures = []
    for index, name in enumerate(task["evaluator"]["func"]):
        spec = task["evaluator"]["expected"][index]
        gold = Path(cache) / spec["dest"]
        if not gold.is_file():
            raise GradingEvidenceError("Missing gold image for reference sanity check")
        score = float(native_metrics[name](str(gold), str(gold)))
        if score != 1.0:
            failures.append({"function": name, "gold_self_score": score})
    return failures
