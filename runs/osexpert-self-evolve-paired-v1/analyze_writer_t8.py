"""Inspect closed Writer T8 artifacts and original native scores; no API/VM calls."""
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re

from docx import Document
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parent
TASK = "libreoffice_writer/libreoffice_writer_T8"
SOURCE = Path("/xuanwu-tank/center/dannie/projects/26summer/projects/self-evolving-agents/"
              "harness-repro/benchmarks/OSWorld/desktop_env/evaluators/metrics/docs.py")
NAMES = ("compare_docx_files", "compare_line_spacing")


def paragraph_record(paragraph, index):
    spacing = paragraph.paragraph_format.line_spacing
    effective = spacing
    style = paragraph.style
    visited = set()
    while effective is None and style is not None and style.style_id not in visited:
        visited.add(style.style_id)
        effective = style.paragraph_format.line_spacing
        style = style.base_style
    return {"index": index, "text": paragraph.text, "direct_spacing": spacing,
            "direct_spacing_rule": str(paragraph.paragraph_format.line_spacing_rule),
            "effective_spacing_from_paragraph_or_style": effective}


def inspect(path):
    document = Document(str(path))
    paragraphs = [paragraph_record(paragraph, index)
                  for index, paragraph in enumerate(document.paragraphs)]
    table_sections, section = [], None
    for node in document.element.body:
        if node.tag.endswith("}p"):
            text = Paragraph(node, document).text.strip()
            if text in {"Setting", "Assessment"}:
                section = text.lower()
        elif node.tag.endswith("}tbl"):
            table_sections.append(section)
    tables = [{"index": index, "section": table_sections[index],
               "cell_texts": [[" ".join(cell.text.split()) for cell in row.cells] for row in table.rows],
               "paragraphs": [paragraph_record(Paragraph(node, table), number)
                              for number, node in enumerate(table._tbl.xpath(".//w:p"))]}
              for index, table in enumerate(document.tables)]
    setting = next((item["index"] for item in paragraphs if item["text"].strip() == "Setting"), None)
    assessment = next((item["index"] for item in paragraphs if item["text"].strip() == "Assessment"), None)
    intro = paragraphs[:setting] if setting is not None else []
    nonempty = [item for item in intro if item["text"].strip()]
    setting_items = paragraphs[setting:assessment] if setting is not None and assessment is not None else []
    assessment_items = paragraphs[assessment:] if assessment is not None else []
    selected_setting = [item for item in setting_items if item["text"].strip()]
    selected_assessment = [item for item in assessment_items if item["text"].strip()]
    setting_table_paragraphs = [item for table in tables if table["section"] == "setting"
                                for item in table["paragraphs"] if item["text"].strip()]
    return {
        "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "paragraphs": paragraphs, "paragraph_count": len(paragraphs),
        "table_count": len(document.tables),
        "tables": tables,
        "whitespace_normalized_text": " ".join(" ".join(item["text"] for item in paragraphs).split()),
        "setting_index": setting, "assessment_index": assessment,
        "intro_nonempty_texts": [item["text"].strip() for item in nonempty],
        "intro_blank_counts_between_sentences": [right["index"] - left["index"] - 1
                                                 for left, right in zip(nonempty, nonempty[1:])],
        "intro_blank_paragraphs_before_setting": setting - nonempty[-1]["index"] - 1 if nonempty else None,
        "setting_nonempty_spacing_1_15": bool(selected_setting) and all(
            item["effective_spacing_from_paragraph_or_style"] == 1.15 for item in selected_setting),
        "assessment_nonempty_spacing_2": bool(selected_assessment) and all(
            item["effective_spacing_from_paragraph_or_style"] == 2 for item in selected_assessment),
        "setting_table_nonempty_spacing_1_15": bool(setting_table_paragraphs) and all(
            item["effective_spacing_from_paragraph_or_style"] == 1.15 for item in setting_table_paragraphs),
        "spacing_scope": "Paragraph and style chain only. Unresolved values remain null; document-wide "
                         "defaults and full rendered layout are not inferred. Native metric normalization "
                         "of direct null spacing to1 is reproduced separately.",
    }


def main():
    source = SOURCE.read_text()
    functions = [node for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef) and node.name in NAMES]
    assert len(functions) == len(NAMES)
    namespace = {"Document": Document, "logger": logging.getLogger("writer_t8_native"), "re": re}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(SOURCE), "exec"), namespace)
    summary = json.loads((ROOT / "summary.json").read_text())
    base = ROOT / "cache/evolved/osexpert_libreoffice_writer_libreoffice_writer_T8"
    original = inspect(next(base.glob("*_CCCH9003_Tutorial_guidelines.docx")))
    gold = inspect(base / "libreoffice_writerT8.docx")
    arms = {}
    for row in summary["tasks"]:
        if row["original_task"] != TASK:
            continue
        arm = row["variant"]
        cache = ROOT / "cache" / arm / "osexpert_libreoffice_writer_libreoffice_writer_T8"
        path = cache / "CCCH9003_Tutorial_guidelines.docx"
        result = inspect(path)
        folder = ROOT / row["task"]
        native = [{"function": name, "score": float(namespace[name](str(path), gold["path"]))}
                  for name in NAMES]
        assert native == json.loads((folder / "grading_components.json").read_text())
        actions_path = folder / "actions.jsonl"
        actions = ([json.loads(line) for line in actions_path.read_text().splitlines()]
                   if actions_path.exists() else [])
        events = [json.loads(line) for line in (folder / "api_requests.jsonl").read_text().splitlines()]
        requests = {event["request"]: event for event in events if event["event"] == "model_request"}
        cuts = [{"request": event["request"], "seconds": requests[event["request"]]["seconds"],
                 "completion_tokens": event.get("usage", {}).get("completion_tokens"),
                 "reasoning_tokens": event.get("usage", {}).get("completion_tokens_details", {}).get("reasoning_tokens")}
                for event in events if event["event"] == "model_response"
                and event.get("finish_reason") == "length" and not event.get("tool_calls")]
        history = json.loads((folder / "trajectory.json").read_text())["extra_records"]["trajectory"]["chat_history"]
        spacing_differences = []
        for candidate, target in zip(result["paragraphs"], gold["paragraphs"]):
            left, right = (item["direct_spacing"] if item["direct_spacing"] is not None else 1
                           for item in (candidate, target))
            if left != right:
                spacing_differences.append({"index": candidate["index"], "candidate_text": candidate["text"],
                                            "gold_text": target["text"], "candidate_direct_normalized": left,
                                            "gold_direct_normalized": right})
        arms[arm] = {
            "summary": row, "result": result, "native_components_reproduced": native,
            "normalized_text_preserved_from_input": result["whitespace_normalized_text"] == original["whitespace_normalized_text"],
            "intro_sentence_texts_match_gold": result["intro_nonempty_texts"] == gold["intro_nonempty_texts"],
            "intro_blank_counts_match_gold": result["intro_blank_counts_between_sentences"] == gold["intro_blank_counts_between_sentences"],
            "paragraph_count_matches_gold": result["paragraph_count"] == gold["paragraph_count"],
            "normalized_table_cell_text_preserved": [table["cell_texts"] for table in result["tables"]]
                                                    == [table["cell_texts"] for table in original["tables"]],
            "table_paragraph_spacing_differences_vs_gold": [
                {"table_index": candidate_table["index"], "paragraph_index": candidate["index"],
                 "candidate_text": candidate["text"], "gold_text": target["text"],
                 "candidate_spacing": candidate["effective_spacing_from_paragraph_or_style"],
                 "gold_spacing": target["effective_spacing_from_paragraph_or_style"]}
                for candidate_table, gold_table in zip(result["tables"], gold["tables"])
                for candidate, target in zip(candidate_table["paragraphs"], gold_table["paragraphs"])
                if candidate["effective_spacing_from_paragraph_or_style"]
                != target["effective_spacing_from_paragraph_or_style"]],
            "native_spacing_differences_by_index": spacing_differences,
            "index_comparison_scope": "Spacing mismatches are by position; if text/counts differ, they are not a semantic paragraph alignment.",
            "result_byte_identical_to_input": result["sha256"] == original["sha256"],
            "literal_done_called": any(action["command"] == "DONE" for action in actions),
            "literal_fail_called": any(action["command"] == "FAIL" for action in actions),
            "failed_tool_responses": [response for turn in history for response in turn["tool_responses"]
                                      if response.get("ok") is False],
            "http_status_counts": dict(Counter(str(event.get("status_code", "transport_error"))
                                               for event in events if event["event"] == "api_attempt")),
            "length_responses_without_action": cuts,
        }
    output = {"generated_at": datetime.now(timezone.utc).isoformat(), "task": TASK,
              "pair_complete": len(arms) == 2, "native_source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
              "scope": "Only closed episodes. Original native functions extracted unchanged by AST; "
                       "independent saved paragraph/text/spacing checks do not replace frozen scores. "
                       "No model, VM or network requests.",
              "input": original, "gold": gold, "arms": arms}
    (ROOT / "writer_t8_pair_verification.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"pair_complete": output["pair_complete"], "arms": {
        arm: {"score": item["summary"]["score"], "status": item["summary"]["status"],
              "native_components": item["native_components_reproduced"],
              "text_preserved": item["normalized_text_preserved_from_input"],
              "intro_sentences_match": item["intro_sentence_texts_match_gold"],
              "intro_blanks_match": item["intro_blank_counts_match_gold"],
              "paragraph_count": item["result"]["paragraph_count"],
              "setting_spacing": item["result"]["setting_nonempty_spacing_1_15"],
              "setting_table_spacing": item["result"]["setting_table_nonempty_spacing_1_15"],
              "table_text_preserved": item["normalized_table_cell_text_preserved"],
              "assessment_spacing": item["result"]["assessment_nonempty_spacing_2"]}
        for arm, item in arms.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
