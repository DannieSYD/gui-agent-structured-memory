"""Inspect closed Writer T3 records and unchanged native functions; no API/VM calls."""
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
from io import StringIO
import json
import logging
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT

ROOT = Path(__file__).resolve().parent
TASK = "libreoffice_writer/libreoffice_writer_T3"
SOURCE = Path("/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/"
              "harness-repro/benchmarks/OSWorld/desktop_env/evaluators/metrics/docs.py")
NAMES = ("is_first_line_centered", "contains_page_break", "find_default_font")
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def inspect_file(path):
    with ZipFile(path) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find("w:body", NS)
        styles = ET.fromstring(archive.read("word/styles.xml"))
    blocks = []
    for index, node in enumerate(body):
        blocks.append({"index": index, "kind": node.tag.split("}")[-1],
                       "text_preview": "".join(node.itertext())[:100],
                       "run_page_breaks": len(node.findall('.//w:br[@w:type="page"]', NS))})
    defaults = styles.find("w:docDefaults/w:rPrDefault/w:rPr/w:rFonts", NS)
    document = Document(str(path))
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "body_text_nodes": [node.text or "" for node in body.findall(".//w:t", NS)],
            "run_page_breaks": len(body.findall('.//w:br[@w:type="page"]', NS)),
            "direct_page_break_before_count": len(body.findall(".//w:pageBreakBefore", NS)),
            "section_properties_count": len(body.findall(".//w:sectPr", NS)),
            "body_blocks": blocks,
            "body_paragraph_alignments": [
                {"index": index, "text_preview": paragraph.text[:100],
                 "direct_alignment": str(paragraph.alignment),
                 "immediate_style_alignment": str(paragraph.style.paragraph_format.alignment)}
                for index, paragraph in enumerate(document.paragraphs)],
            "document_default_font_attributes": dict(defaults.attrib) if defaults is not None else {},
            "font_scope": "DOCX defaults only; does not establish application registry settings.",
            "layout_scope": "Saved XML structure; native page-break presence is not a rendered blank-page check."}


def main():
    text = SOURCE.read_text()
    functions = [node for node in ast.parse(text).body
                 if isinstance(node, ast.FunctionDef) and node.name in NAMES]
    assert len(functions) == len(NAMES)
    errors = StringIO()
    logger = logging.getLogger("writer_t3_native_reproduction")
    logger.handlers = [logging.StreamHandler(errors)]
    logger.propagate = False
    namespace = {"Document": Document, "WD_PARAGRAPH_ALIGNMENT": WD_PARAGRAPH_ALIGNMENT,
                 "ET": ET, "logger": logger}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(SOURCE), "exec"), namespace)
    summary = json.loads((ROOT / "summary.json").read_text())
    definition = json.loads((ROOT / "task_definitions" / (TASK + ".json")).read_text())
    arms = {}
    for row in summary["tasks"]:
        if row["original_task"] != TASK:
            continue
        arm = row["variant"]
        cache = ROOT / "cache" / arm / "osexpert_libreoffice_writer_libreoffice_writer_T3"
        source = inspect_file(next(cache.glob("*_Constitution_Template_With_Guidelines.docx")))
        result = inspect_file(cache / "Constitution_Template_With_Guidelines.docx")
        scores = []
        for name, expected in zip(NAMES, definition["evaluator"]["expected"]):
            function = namespace[name]
            score = (function(result["path"]) if expected is None
                     else function(result["path"], expected["rules"]))
            scores.append({"function": name, "score": float(score)})
        folder = ROOT / row["task"]
        recorded = json.loads((folder / "grading_components.json").read_text())
        assert scores == recorded, "Reproduced native component scores differ"
        actions = [json.loads(line) for line in (folder / "actions.jsonl").read_text().splitlines()]
        ctrl_s_steps = [action["step"] for action in actions if any(
            isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "hotkey" and all(isinstance(arg, ast.Constant) for arg in node.args)
            and tuple(arg.value for arg in node.args) == ("ctrl", "s")
            for node in ast.walk(ast.parse(action["command"])))]
        events = [json.loads(line) for line in (folder / "api_requests.jsonl").read_text().splitlines()]
        history = json.loads((folder / "trajectory.json").read_text())["extra_records"]["trajectory"]["chat_history"]
        arms[arm] = {
            "summary": row, "input": source, "result": result, "native_components_reproduced": scores,
            "all_body_text_nodes_preserved": source["body_text_nodes"] == result["body_text_nodes"],
            "result_byte_identical_to_input": source["sha256"] == result["sha256"],
            "agent_ctrl_s_action_steps": ctrl_s_steps,
            "literal_done_called": any(action["command"] == "DONE" for action in actions),
            "failed_tool_calls": sum(response.get("ok") is False for turn in history
                                     for response in turn["tool_responses"]),
            "http_status_counts": dict(Counter(str(event.get("status_code", "transport_error"))
                                               for event in events if event["event"] == "api_attempt")),
            "length_responses_without_action": sum(event["event"] == "model_response"
                                                    and event.get("finish_reason") == "length"
                                                    and not event.get("tool_calls") for event in events),
        }
    output = {"generated_at": datetime.now(timezone.utc).isoformat(), "task": TASK,
              "pair_complete": len(arms) == 2,
              "predeclared_exclusion": summary["audit_exclusions"][TASK],
              "native_source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
              "native_function_implementation": "Unchanged functions extracted from the recorded native source by AST.",
              "native_errors": errors.getvalue(), "arms": arms,
              "interpretation": "Retain raw scores and original exclusion. The default-font function parses DOCX "
                                "as registry XML; its zero cannot establish failed font setting. "
                                "Other native components and saved structures are reported separately. "
                                "No primary win or regression is credited on this pre-excluded task."}
    (ROOT / "writer_t3_pair_verification.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"pair_complete": output["pair_complete"], "arms": {
        arm: {"score": item["summary"]["score"], "status": item["summary"]["status"],
              "components": item["native_components_reproduced"],
              "body_text_preserved": item["all_body_text_nodes_preserved"],
              "result_byte_identical_to_input": item["result_byte_identical_to_input"],
              "agent_ctrl_s_action_steps": item["agent_ctrl_s_action_steps"],
              "run_page_breaks": item["result"]["run_page_breaks"],
              "direct_page_break_before_count": item["result"]["direct_page_break_before_count"]}
        for arm, item in arms.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
