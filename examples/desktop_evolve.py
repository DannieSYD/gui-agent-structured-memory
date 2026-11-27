"""Distill a frozen, provenance-checked GUI lesson library from development runs."""
import argparse
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import time

from examples.osworld import GUI_METHODS, MeasuredTransport, validate_command
from openvlharness.services.models import ModelAdapter


DEVELOPMENT_TASKS = [
    "gimp/gimp_T1", "gimp/gimp_T2",
    "libreoffice_calc/libreoffice_calc_T4", "libreoffice_calc/libreoffice_calc_T8",
    "libreoffice_impress/libreoffice_impress_T2", "libreoffice_impress/libreoffice_impress_T4",
    "libreoffice_writer/libreoffice_writer_T1", "libreoffice_writer/libreoffice_writer_T5",
]

DISTILL_PROMPT = """Learn reusable desktop operating lessons from the supplied development
trajectories and their outcome feedback. Return only a JSON object with a
\"lessons\" list of exactly 6 concise objects. Each object must have:
id (short snake_case), scope (general, gimp, libreoffice_calc,
libreoffice_impress, or libreoffice_writer), text (actionable, <=650 characters),
and evidence (one or two {task, turn} objects, referencing actual supplied turns).
Use concise English lessons. Cover mistakes supported by evidence and successful
workflows that transfer to different tasks. Do not memorize task instructions,
specific values, filenames, cell ranges, coordinates, answers or judge details.
Only GUI actions are available. Do not suggest shell/code execution, filesystem
APIs, or reference access. At most one tool call is permitted per turn. Text may
explain how to perform GUI operations with supported PyAutoGUI calls.
Successful final artifacts can coexist with timeout; prioritize accomplishing
all requirements, saving, and finishing rather than repeated visual checking.
Evidence contains no private grading rules or reference files. Infrastructure
failures are not evidence of an incorrect GUI strategy. Do not invent causes.
"""


def build_corpus(root, task_names):
    summary = json.loads((root / "summary.json").read_text())
    rows = {row["task"]: row for row in summary["tasks"]}
    corpus = []
    for name in task_names:
        row = rows[name]
        path = root / name / "trajectory.json"
        turns = json.loads(path.read_text())["extra_records"]["trajectory"]["chat_history"]
        evidence = []
        for turn in turns:
            assistant = turn["assistant"]
            evidence.append({"turn": turn["turn"], "observation": assistant["content"][:350],
                "calls": [{"name": call["name"], "arguments": str(call["args"])[:900]}
                          for call in assistant["tool_calls"]],
                "tool_errors": [response["error"] for response in turn["tool_responses"]
                                if not response.get("ok")]})
        corpus.append({"task": name, "instruction": row["instruction"], "status": row["status"],
            "score": row.get("score") if row["status"] in {"completed", "budget_exhausted"} else None,
            "seconds": row["seconds"], "steps": row.get("steps", 0), "turns": evidence,
            "trajectory_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return corpus


def validate_lessons(lessons, corpus):
    if not isinstance(lessons, list) or not 1 <= len(lessons) <= 12:
        raise ValueError("Expected 1 to 12 lessons")
    sources = {row["task"]: {turn["turn"] for turn in row["turns"]} for row in corpus}
    identifiers = set()
    for lesson in lessons:
        if set(lesson) != {"id", "scope", "text", "evidence"}:
            raise ValueError("Unexpected lesson fields")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", lesson["id"]) or lesson["id"] in identifiers:
            raise ValueError("Lesson IDs must be unique snake_case strings")
        identifiers.add(lesson["id"])
        if lesson["scope"] not in {"general", "gimp", "libreoffice_calc", "libreoffice_impress", "libreoffice_writer"}:
            raise ValueError("Unknown lesson scope")
        text = lesson["text"]
        if not isinstance(text, str) or not 20 <= len(text) <= 650:
            raise ValueError("Lesson text must be 20 to 650 characters")
        if any(name in text for name in sources) or re.search(r"/home/|https?://|\.xlsx\b|\.docx\b|\.pptx\b", text):
            raise ValueError("Lesson contains task-specific paths or filenames")
        if not lesson["evidence"]:
            raise ValueError("A lesson must cite observed development evidence")
        for evidence in lesson["evidence"]:
            if set(evidence) != {"task", "turn"} or evidence["turn"] not in sources.get(evidence["task"], set()):
                raise ValueError("Lesson cites evidence outside the development corpus")


def retrieve_lessons(library, task_name):
    app = task_name.split("/")[0]
    lessons = [lesson for lesson in library["lessons"] if lesson["scope"] in {"general", app}]
    return lessons


def lesson_prompt(lessons):
    return ("\nReusable lessons learned from separate development trajectories:\n" +
            "\n".join(f"- {lesson['text']}" for lesson in lessons) +
            "\nApply these only when they fit the visible current task; never assume an old UI state.\n")


def contract_evidence():
    probes = []
    for command in ["pyautogui.typewrite('text', interval=0.05)", "pyautogui.write('text')",
                    "pyautogui.click(10, 20, clicks=3)", "pyautogui.tripleClick(10, 20)",
                    "pyautogui.screenshot()"]:
        try:
            validate_command(command)
            accepted = True
        except ValueError:
            accepted = False
        probes.append({"command": command, "accepted": accepted})
    return {"supported_pyautogui_methods": sorted(GUI_METHODS), "executable_probes": probes,
        "facts": ["Literal keyword arguments and pyautogui.write ARE supported.",
                  "A rejected multi-call sequence rejects the entire command; do not blame an accepted subcall.",
                  "A timeout does not force score zero; 6 original tasks passed at timeout.",
                  "Only completed edits and the native evaluator determine the score; DONE is the intended stop protocol.",
                  "Zoom padding must be at least 50; Zoom coordinates use 0-1000, desktop clicks use screenshot pixels."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prompt-key", action="store_true")
    parser.add_argument("--base-url", default="https://api-staging.flashflame.ai/v1")
    parser.add_argument("--refine-candidate", type=Path,
                        help="Repair a candidate using executable contract counterexamples before evaluation")
    args = parser.parse_args()
    key = os.environ.get("FLASHFLAME_API_KEY")
    if not key and args.prompt_key:
        key = getpass.getpass("API key (hidden): ")
    if not key:
        parser.error("Set FLASHFLAME_API_KEY or use --prompt-key")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    corpus = build_corpus(args.baseline, DEVELOPMENT_TASKS)
    serialized = json.dumps(corpus, ensure_ascii=False)
    (args.output_dir / "development_corpus.json").write_text(serialized)
    contract = contract_evidence()
    (args.output_dir / "contract_evidence.json").write_text(json.dumps(contract, indent=2))
    teacher_input = {"development_trajectories": corpus, "authoritative_tool_contract": contract}
    if args.refine_candidate:
        teacher_input["candidate_to_repair"] = json.loads(args.refine_candidate.read_text())["lessons"]
        teacher_input["repair_instruction"] = (
            "Correct contradictions with the executable contract. In particular keyword arguments and write are accepted; "
            "tripleClick and screenshot are not. Remove false claims that timeout always forces zero. "
            "Keep only evidenced transferable advice, and include valid Zoom padding/coordinate advice. "
            "Return the complete corrected six-lesson JSON, not a critique.")
    adapter = ModelAdapter({"alias": "kimi-k3", "base": args.base_url, "key": key,
                            "max_tokens": 16384, "timeout": 240, "retry": 5})
    transport = MeasuredTransport(adapter, args.output_dir, time.monotonic() + 900)
    adapter.requester = transport
    response = adapter.request([{"role": "system", "content": DISTILL_PROMPT},
                                {"role": "user", "content": json.dumps(teacher_input, ensure_ascii=False)}], None, "none")
    content = adapter.parse(response, 0)[0].strip()
    (args.output_dir / "teacher_response.json").write_text(json.dumps({
        "content": content, "usage": response.get("usage"),
        "finish_reason": response.get("choices", [{}])[0].get("finish_reason"),
        "api": transport.summary()}, ensure_ascii=False, indent=2))
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    payload = json.loads(content)
    lessons = payload["lessons"]
    validate_lessons(lessons, corpus)
    all_tasks = json.loads((args.baseline / "summary.json").read_text())["task_names"]
    library = {"version": 1, "method": "trajectory_distillation", "teacher": "kimi-k3",
        "development_tasks": DEVELOPMENT_TASKS,
        "transfer_tasks": [name for name in all_tasks if name not in DEVELOPMENT_TASKS],
        "split_caveat": "Retrospective split after baseline: analyst saw all baseline outcomes. Not an untouched external test.",
        "corpus_sha256": hashlib.sha256(serialized.encode()).hexdigest(),
        "teacher_prompt_sha256": hashlib.sha256(DISTILL_PROMPT.encode()).hexdigest(),
        "contract_evidence": contract,
        "refined_candidate_sha256": hashlib.sha256(args.refine_candidate.read_bytes()).hexdigest() if args.refine_candidate else None,
        "teacher_usage": response.get("usage"), "teacher_api": transport.summary(),
        "lessons": lessons}
    path = args.output_dir / "library.json"
    path.write_text(json.dumps(library, indent=2, ensure_ascii=False))
    print(json.dumps({"event": "library_frozen", "path": str(path), "lessons": len(lessons),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "api": transport.summary()}), flush=True)


if __name__ == "__main__":
    main()
