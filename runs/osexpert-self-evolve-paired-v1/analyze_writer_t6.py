"""Inspect closed Writer T6 episodes; never contact the VM or model endpoint."""
import ast
from collections import Counter
from io import BytesIO
import hashlib
import json
import logging
from pathlib import Path
import posixpath
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from docx import Document
from docx.shared import RGBColor
from PIL import Image
from skimage.color import deltaE_ciede2000, rgb2lab

ROOT = Path(__file__).resolve().parent
TASK = "libreoffice_writer/libreoffice_writer_T6"
SOURCE = Path("/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/"
              "harness-repro/benchmarks/OSWorld/desktop_env/evaluators/metrics/docs.py")
NATIVE_FUNCTIONS = {"compare_docx_files", "evaluate_colored_words_in_tables",
                    "compare_docx_images", "check_italic_font_size_14"}
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}


def inspect(path):
    doc = Document(str(path))
    body_runs = [run for paragraph in doc.paragraphs for run in paragraph.runs if run.text.strip()]
    table_runs = [run for table in doc.tables for row in table.rows for cell in row.cells
                  for paragraph in cell.paragraphs for run in paragraph.runs if run.text.strip()]
    def run_data(run):
        return {"text": run.text, "italic": run.italic,
                "size": run.font.size.pt if run.font.size else None,
                "rgb": str(run.font.color.rgb) if run.font.color.rgb else None}
    with ZipFile(path) as archive:
        xml = ET.fromstring(archive.read("word/document.xml"))
        relationships = {node.attrib["Id"]: node.attrib["Target"] for node in
                         ET.fromstring(archive.read("word/_rels/document.xml.rels"))}
        events, pictures = [], []
        for node in xml.find("w:body", NS).iter():
            if node.tag == "{" + NS["w"] + "}t" and (node.text or "").strip():
                events.append({"kind": "text", "text": node.text})
            elif node.tag == "{" + NS["a"] + "}blip":
                target = relationships.get(node.get("{" + NS["r"] + "}embed"))
                if target:
                    member = target.lstrip("/") if target.startswith("/") else posixpath.normpath("word/" + target)
                    image = Image.open(BytesIO(archive.read(member)))
                    pictures.append({"member": member, "size": list(image.size),
                                     "rgba_sha256": hashlib.sha256(image.convert("RGBA").tobytes()).hexdigest()})
                    events.append({"kind": "image", "member": member})
    nonitalic = [run for run in body_runs + table_runs if not run.italic]
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "body_text": [p.text for p in doc.paragraphs if p.text.strip()],
            "table_cells": [[[cell.text for cell in row.cells] for row in table.rows] for table in doc.tables],
            "italic_runs": [run_data(run) for run in body_runs + table_runs if run.italic],
            "nonitalic_explicit_sizes": dict(Counter(str(run.font.size.pt if run.font.size else None)
                                                    for run in nonitalic)),
            "table_runs": [run_data(run) for run in table_runs], "referenced_images": pictures,
            "body_content_order": events,
            "first_content_is_image": bool(events and events[0]["kind"] == "image"),
            "placement_scope": "XML flow/anchor order; floating visual placement may need screenshot inspection."}


def color_diagnostics(runs):
    checked = []
    for run in runs:
        target = "FF0000" if run["text"][0].lower() in "aeiou" else "0000FF"
        actual = run["rgb"]
        distance = None
        if actual:
            rgb = [int(actual[index:index + 2], 16) / 255 for index in (0, 2, 4)]
            expected = [int(target[index:index + 2], 16) / 255 for index in (0, 2, 4)]
            distance = float(deltaE_ciede2000(rgb2lab(rgb), rgb2lab(expected)))
        checked.append({"text": run["text"], "rgb": actual, "native_target": target,
                        "native_delta_e": distance,
                        "within_native_threshold": distance is not None and distance <= 3.5})
    return {"native_threshold": 3.5, "runs": checked,
            "all_within_native_threshold": all(item["within_native_threshold"] for item in checked)}


def main():
    text = SOURCE.read_text()
    nodes = [node for node in ast.parse(text).body
             if isinstance(node, ast.FunctionDef) and node.name in NATIVE_FUNCTIONS]
    namespace = {"Document": Document, "Image": Image, "BytesIO": BytesIO, "re": re,
                 "RGBColor": RGBColor, "rgb2lab": rgb2lab, "deltaE_ciede2000": deltaE_ciede2000,
                 "logger": logging.getLogger("writer_t6_diagnostics")}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), namespace)
    definition = json.loads((ROOT / "task_definitions" / (TASK + ".json")).read_text())
    cache = ROOT / "cache/evolved/osexpert_libreoffice_writer_libreoffice_writer_T6"
    original = inspect(next(cache.glob("*_Dolch_Sight_Words_Primer.docx")))
    gold = inspect(cache / "libreoffice_writerT6.docx")
    output = {"task": TASK, "fold": "transfer", "native_source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
              "function_sha256": {node.name: hashlib.sha256(ast.get_source_segment(text, node).encode()).hexdigest()
                                   for node in nodes}, "input": original, "gold": gold, "arms": {},
              "scope": "Unchanged native functions plus saved-artifact diagnostics; no replacement scores or new exclusions."}
    output["gold_color_diagnostics"] = color_diagnostics(gold["table_runs"])
    output["gold_native_selfcheck"] = []
    for name in definition["evaluator"]["func"]:
        try:
            output["gold_native_selfcheck"].append({"function": name,
                "score": float(namespace[name](gold["path"], gold["path"]))})
        except Exception as exc:
            output["gold_native_selfcheck"].append({"function": name, "error": str(exc)})
    for arm in ("control", "evolved"):
        episode = ROOT / arm / TASK
        if not (episode / "summary.json").exists():
            continue
        result = ROOT / "cache" / arm / "osexpert_libreoffice_writer_libreoffice_writer_T6/Dolch_Sight_Words_Primer.docx"
        candidate = inspect(result)
        reproduced = []
        for name in definition["evaluator"]["func"]:
            try:
                reproduced.append({"function": name, "score": float(namespace[name](str(result), gold["path"]))})
            except Exception as exc:
                reproduced.append({"function": name, "error": str(exc)})
        recorded = json.loads((episode / "grading_components.json").read_text())
        actions = [json.loads(line) for line in (episode / "actions.jsonl").read_text().splitlines()]
        events = [json.loads(line) for line in (episode / "api_requests.jsonl").read_text().splitlines()]
        requests = {event["request"]: event for event in events if event["event"] == "model_request"}
        truncated = [{"request": event["request"], "seconds": requests[event["request"]]["seconds"],
                      "usage": event.get("usage")} for event in events
                     if event["event"] == "model_response" and event.get("finish_reason") == "length"
                     and not event.get("tool_calls")]
        output["arms"][arm] = {"summary": json.loads((episode / "summary.json").read_text()),
                               "native_components": recorded, "native_reproduced": reproduced,
                               "native_reproduction_matches": reproduced == recorded,
                               "artifact": candidate, "table_cells_match_input": candidate["table_cells"] == original["table_cells"],
                               "body_text_matches_input": candidate["body_text"] == original["body_text"],
                               "color_diagnostics": color_diagnostics(candidate["table_runs"]),
                               "no_action_truncations": truncated,
                               "http_status_counts": dict(Counter(str(event.get("status_code") or "transport_error")
                                                                  for event in events if event["event"] == "api_attempt")),
                               "done_called": any(action.get("done") for action in actions)}
    output["complete_pair"] = len(output["arms"]) == 2
    (ROOT / "writer_t6_artifact_diagnostics.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"complete_pair": output["complete_pair"], "arms": {
        arm: {"score": data["summary"]["score"], "native_reproduced": data["native_reproduced"],
              "native_reproduction_matches": data["native_reproduction_matches"],
              "table_cells_match_input": data["table_cells_match_input"],
              "first_content_is_image": data["artifact"]["first_content_is_image"],
              "italic_runs": data["artifact"]["italic_runs"]} for arm, data in output["arms"].items()}}))


if __name__ == "__main__":
    main()
