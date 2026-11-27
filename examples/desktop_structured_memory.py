"""Experimental task DAG, immutable snapshots and exact multimodal references.

This augments the native image registry; it does not read benchmark files,
expected answers, spreadsheets or evaluator state during inference.
"""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import re
import threading

from PIL import Image

from openvlharness.capabilities._base import failure
from openvlharness.contracts import ArtifactRef, CapabilityResult
from openvlharness.memory.store import MemoryStore


MEMORY_PROMPT = """
Issue one function call per assistant turn, as required by the Kimi profile.
Use Task_Memory as an actual working memory for this episode. It stores a
recursive task/subtask graph, dependencies, tool inputs/outputs, screenshots,
immutable Mermaid snapshots, and precise refs. First decompose task into
subtasks, then focus one ready subtask. Shared desktop actions are serial even
when the logical graph permits parallel work. Before your first desktop action,
recall the task text, a Mermaid node, and a relevant screenshot crop using refs.
Read the emitted structured-memory snapshot before making subsequent decisions.
Use recall again to inspect earlier outputs or compare a region after changes.
Image refs use ORIGINAL SCREENSHOT PIXELS and padding in pixels, unlike the
separate Zoom_In_Tool's normalized coordinates. Never guess an image ID.
Text refs identify a record and input.text/output.text, with optional character
start/end. Mermaid refs identify an immutable snapshot and a node. Image refs
identify source_image_id, coords=[left,top,right,bottom], padding.
Errors/timeouts stay unconfirmed. On an error, expand a recovery child before
continuing; do not mark failed or uninspected work complete. The verify operation
requires your explicit visual verification plus a RECALLED post-action image
ref. A checkmark means model-verified, not externally graded. Parent completion
requires verified children. Inspect and verify each required outcome, save the
document, then DONE. Do not access graders or reference files.
"""


def append_json(path, value):
    with Path(path).open("a") as stream:
        stream.write(json.dumps(value, ensure_ascii=False) + "\n")


def compact(value):
    if isinstance(value, dict):
        return {k: compact(v) for k, v in value.items()
                if "base64" not in k and k not in {"screenshot", "image_parts"}}
    if isinstance(value, list):
        return [compact(v) for v in value]
    if isinstance(value, str):
        return "[image bytes in registry]" if value.startswith("data:image/") else value[:5000]
    return value


class StructuredMemory(MemoryStore):
    def __init__(self, directory):
        super().__init__(modules=("image", "tool_context"))
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.nodes, self.records, self.snapshots = {}, {}, {}
        self.focus = "task"
        self.version = 0
        self.last_snapshot = None
        self.last_event = None
        self.recalled_refs = []
        self.has_initial_crop_read = False
        self.ref_kinds_read = set()
        self.desktop_lock = threading.Lock()
        self.model_reads = []

    def start(self, question):
        super().start(question)
        text = "\n".join(item.get("value", "") for item in question if item.get("type") == "text")
        self.nodes = {"task": {"id": "task", "parent": None, "label": "Complete the requested task",
                     "status": "pending", "depends_on": [], "execution": "serial", "verified": False,
                     "error_unresolved": False}}
        self.record("initial", text, "Initial desktop observation", images=list(self.state.images.registry))
        return self.build_environment_update()

    def mermaid(self):
        ids = {key: f"n{i}" for i, key in enumerate(self.nodes)}
        lines = ["flowchart TD"]
        icons = {"pending": "○", "active": "▶", "unconfirmed": "?", "error": "✗", "timeout": "⏱"}
        for key, node in self.nodes.items():
            icon = "✅" if node["status"] == "done" and node["verified"] and not node["error_unresolved"] else icons.get(node["status"], "?")
            label = node["label"].replace('"', "'").replace("\n", " ").replace("✅", "")[:180]
            lines.append(f'  {ids[key]}["{icon} {key}: {label} ({node["execution"]})"]')
        for key, node in self.nodes.items():
            if node["parent"]:
                lines.append(f'  {ids[node["parent"]]} --- {ids[key]}')
            for dependency in node["depends_on"]:
                lines.append(f"  {ids[dependency]} --> {ids[key]}")
        return "\n".join(lines)

    def snapshot(self):
        key = f"snapshot_{self.version:04d}"
        value = {"id": key, "version": self.version, "focus": self.focus, "nodes": copy.deepcopy(self.nodes),
                 "mermaid": self.mermaid(), "last_record": self.last_event,
                 "image_ids": list(self.state.images.registry), "completion_provenance": "model visual verification; no subtask oracle"}
        if key in self.snapshots:
            return self.snapshots[key]
        self.snapshots[key] = value
        (self.directory / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2))
        (self.directory / f"{key}.mmd").write_text(value["mermaid"])
        self.last_snapshot = key
        return value

    def record(self, tool, input_text, output_text, *, images=(), ok=True, refs=None):
        key = f"record_{len(self.records):04d}"
        prior = self.last_snapshot
        previous_images = next((r["output"]["images"] for r in reversed(list(self.records.values())) if r["output"]["images"]), list(images))
        record = {"id": key, "node": self.focus, "tool": tool, "ok": ok,
                  "input": {"text": input_text, "images": previous_images, "mermaid": prior,
                            "refs": copy.deepcopy(self.recalled_refs if refs is None else refs)},
                  "output": {"text": output_text, "images": list(images), "mermaid": None, "refs": []}}
        if self.last_event:
            record["input"]["refs"].append({"kind": "text", "record_id": self.last_event, "field": "output.text"})
        if prior:
            record["input"]["refs"].append({"kind": "mermaid", "snapshot_id": prior, "node_id": self.focus})
        self.records[key] = record
        self.last_event = key
        if self.focus in self.nodes:
            self.nodes[self.focus]["last_record"] = key
            if tool == "Desktop_Action" and ok and self.nodes[self.focus]["status"] != "done":
                self.nodes[self.focus]["status"] = "unconfirmed"
            if not ok:
                self.nodes[self.focus].update(status="error", verified=False, error_unresolved=True)
        self.version += 1
        record["output"]["mermaid"] = self.snapshot()["id"]
        append_json(self.directory / "records.jsonl", record)
        return record

    def build_environment_update(self, *, successful=True):
        # Failed tool observations must still expose the error/recovery graph.
        base = super().build_environment_update(successful=successful)
        if not self.nodes:
            return base
        snapshot = self.snapshot()
        recent = list(self.records.values())[-2:]
        text = f'<structured-memory snapshot="{snapshot["id"]}">\n' + json.dumps(
            {"snapshot": snapshot, "recent_records": recent}, ensure_ascii=False) + "\n</structured-memory>"
        parts = base["content"] if base else []
        if isinstance(parts, str):
            parts = [{"type": "text", "text": parts}]
        return {"role": "user", "content": [*parts, {"type": "text", "text": text}]}

    def note_model_request(self, payload, request_number):
        ids = []
        for message in payload.get("messages", []):
            content = message.get("content") or []
            texts = [content] if isinstance(content, str) else [part.get("text", "") for part in content if isinstance(part, dict)]
            for text in texts:
                ids.extend(re.findall(r'<structured-memory snapshot="(snapshot_\d+)"', text))
        entry = {"request": request_number, "snapshot_ids": list(dict.fromkeys(ids)),
                 "latest_snapshot_in_model_input": ids[-1] if ids else None}
        if ids:
            path = self.directory / (ids[-1] + ".json")
            entry["latest_snapshot_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.model_reads.append(entry)
        append_json(self.directory / "model_input_reads.jsonl", entry)

    def decompose(self, changes):
        nodes = copy.deepcopy(self.nodes)
        for change in changes:
            key = change["id"]
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", key):
                raise ValueError("Invalid node ID")
            if change.get("status", "pending") not in {"pending", "active", "unconfirmed", "error", "timeout"}:
                raise ValueError("Use verify to complete a node")
            node = nodes.setdefault(key, {"id": key, "parent": "task", "label": key, "status": "pending",
                "depends_on": [], "execution": "serial", "verified": False, "error_unresolved": False})
            node.update({k: copy.deepcopy(v) for k, v in change.items() if k in {"parent", "label", "depends_on", "execution", "status"}})
            if key == "task" and node["parent"] is not None:
                raise ValueError("Root cannot have a parent")
            if node["execution"] not in {"serial", "parallel"}:
                raise ValueError("execution must be serial or parallel")
            if node["status"] in {"error", "timeout"}:
                node.update(verified=False, error_unresolved=True)
            if node["status"] != "done":
                node["verified"] = False
        for key, node in nodes.items():
            if node["parent"] is not None and node["parent"] not in nodes:
                raise ValueError("Unknown parent")
            if any(dep not in nodes or dep == key for dep in node["depends_on"]):
                raise ValueError("Unknown/self dependency")
        def acyclic(key, stack, field):
            if key in stack:
                raise ValueError("Task graph cycle")
            edges = nodes[key][field] if field == "depends_on" else [nodes[key][field]] if nodes[key][field] else []
            for edge in edges:
                acyclic(edge, stack | {key}, field)
        for key in nodes:
            acyclic(key, set(), "parent")
            acyclic(key, set(), "depends_on")
        for node in nodes.values():
            if node["parent"] and nodes[node["parent"]]["status"] == "done":
                nodes[node["parent"]].update(status="unconfirmed", verified=False)
        self.nodes = nodes

    def resolve_refs(self, refs):
        resolved, parts, image_ids = [], [], []
        for ref in refs:
            kind = ref["kind"]
            if kind == "text":
                record = self.records[ref["record_id"]]
                if ref.get("field", "output.text") not in {"input.text", "output.text"}:
                    raise ValueError("Text ref field must be input.text or output.text")
                side = ref.get("field", "output.text").split(".")[0]
                text = record[side]["text"]
                start, end = ref.get("start", 0), ref.get("end", len(text))
                if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(text):
                    raise ValueError("Invalid text character range")
                resolved.append({"ref": ref, "text": text[start:end]})
            elif kind == "mermaid":
                snapshot = self.snapshots[ref["snapshot_id"]]
                resolved.append({"ref": ref, "node": copy.deepcopy(snapshot["nodes"][ref["node_id"]]),
                                 "mermaid": snapshot["mermaid"]})
            elif kind == "image":
                source = ref["source_image_id"]
                if source not in self.state.images.registry:
                    raise ValueError("Unknown source_image_id; no single-image fallback")
                coords, padding = ref["coords"], ref.get("padding", 0)
                if len(coords) != 4 or any(type(v) is not int for v in coords) or type(padding) is not int or not 0 <= padding <= 500:
                    raise ValueError("Use four integer pixel coordinates and padding 0..500")
                data = self.state.images.registry[source]["data_url"]
                with Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))) as image:
                    x0, y0, x1, y1 = coords
                    if not 0 <= x0 < x1 <= image.width or not 0 <= y0 < y1 <= image.height:
                        raise ValueError("Crop must be inside the original screenshot")
                    box = [max(0, x0-padding), max(0, y0-padding), min(image.width, x1+padding), min(image.height, y1+padding)]
                    buffer = io.BytesIO(); image.crop(box).save(buffer, "PNG")
                raw = buffer.getvalue(); url = "data:image/png;base64," + base64.b64encode(raw).decode()
                crop_id = self.register_image(url, provenance=f"Structured ref crop of {source}, pixels={box}")
                name = f"ref-{len(list(self.directory.glob('ref-*.png'))):04d}.png"
                (self.directory / name).write_bytes(raw)
                resolved.append({"ref": ref, "image_id": crop_id, "crop_box_pixels": box,
                                 "file": name, "sha256": hashlib.sha256(raw).hexdigest()})
                image_ids.append(crop_id)
                parts.append({"type": "image_url", "image_url": {"url": url}})
                self.has_initial_crop_read = True
            else:
                raise ValueError("Unknown reference kind")
        self.recalled_refs = copy.deepcopy(refs)
        self.ref_kinds_read.update(ref["kind"] for ref in refs)
        append_json(self.directory / "reference_reads.jsonl", {"snapshot": self.last_snapshot, "refs": resolved})
        return resolved, parts, image_ids

    def verify(self, node_id, explanation, refs):
        node = self.nodes[node_id]
        children = [n for n in self.nodes.values() if n["parent"] == node_id]
        if len(explanation.strip()) < 12 or not refs:
            raise ValueError("Verification needs a concrete observation and recalled post-action refs")
        if any(n["status"] != "done" or not n["verified"] for n in children):
            raise ValueError("Unconfirmed children prevent parent completion")
        if node["error_unresolved"]:
            raise ValueError("Unresolved error; expand and verify a recovery child, then recover")
        recent_images = []
        for record in reversed(list(self.records.values())):
            if record["tool"] == "Desktop_Action":
                recent_images = record["output"]["images"]; break
        if not any(ref.get("kind") == "image" and ref.get("source_image_id") in recent_images
                   and ref in self.recalled_refs for ref in refs):
            raise ValueError("Recall a current post-action screenshot crop before verifying")
        node.update(status="done", verified=True, verification={"text": explanation, "refs": refs, "kind": "model_visual"})


class TaskMemoryCapability:
    name = "Task_Memory"

    def public_schema(self):
        return {"type": "function", "function": {"name": self.name,
            "description": "Write/read recursive task memory. decompose adds nodes (parent, depends_on, execution=serial/parallel); focus selects ready work; recall resolves text/Mermaid/image pixel refs; verify records explicit visual completion; recover clears an error only after a verified recovery child.",
            "parameters": {"type": "object", "properties": {
                "op": {"type": "string", "enum": ["decompose", "focus", "recall", "verify", "recover"]},
                "node_id": {"type": "string"}, "text": {"type": "string"},
                "nodes": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "parent": {"type": ["string", "null"]}, "label": {"type": "string"},
                    "depends_on": {"type": "array", "items": {"type": "string"}},
                    "execution": {"type": "string", "enum": ["serial", "parallel"]},
                    "status": {"type": "string", "enum": ["pending", "active", "unconfirmed", "error", "timeout"]}}, "required": ["id"], "additionalProperties": False}},
                "refs": {"type": "array", "items": {"type": "object", "properties": {
                    "kind": {"type": "string", "enum": ["text", "mermaid", "image"]},
                    "record_id": {"type": "string"}, "field": {"type": "string", "enum": ["input.text", "output.text"]},
                    "start": {"type": "integer"}, "end": {"type": "integer"},
                    "snapshot_id": {"type": "string"}, "node_id": {"type": "string"},
                    "source_image_id": {"type": "string"},
                    "coords": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4},
                    "padding": {"type": "integer", "minimum": 0, "maximum": 500}}, "required": ["kind"], "additionalProperties": False}}},
                "required": ["op"], "additionalProperties": False}}}

    def invoke(self, call, memory):
        args = call.arguments; parts, image_ids = [], []
        try:
            op, key = args["op"], args.get("node_id", memory.focus)
            if op == "decompose":
                memory.decompose(args["nodes"])
            elif op == "focus":
                node = memory.nodes[key]
                if node["error_unresolved"] or any(memory.nodes[d]["status"] != "done" for d in node["depends_on"]):
                    raise ValueError("Node blocked; use a ready dependency or recovery child")
                memory.focus = key
                if node["status"] != "done": node["status"] = "active"
            elif op == "recall":
                resolved, parts, image_ids = memory.resolve_refs(args["refs"])
            elif op == "verify":
                memory.verify(key, args["text"], args["refs"])
            elif op == "recover":
                children = [n for n in memory.nodes.values() if n["parent"] == key]
                if not children or not all(n["status"] == "done" and n["verified"] for n in children):
                    raise ValueError("Recover requires verified recovery children")
                if not args.get("text") or not args.get("refs"):
                    raise ValueError("Recover requires evidence and an explanation")
                memory.nodes[key].update(error_unresolved=False, status="unconfirmed", verified=False)
            else:
                raise ValueError("Unsupported memory operation")
            data = {"op": op, "focus": memory.focus, "resolved_refs": resolved if op == "recall" else [],
                    "completion_is": "model-verified; native grading occurs after inference"}
            memory.record(self.name, json.dumps(args), json.dumps(data), images=image_ids, refs=args.get("refs", []))
            data["snapshot"] = memory.snapshot()
            payload = {"ok": True, "tool_name": self.name, "tool_call_id": call.call_id, "result": data, "error": None}
            return CapabilityResult(ok=True, data=data, payload=payload,
                evidence=[{"type": "text", "text": json.dumps(data)}, *parts],
                artifact_refs=[ArtifactRef("image", ref) for ref in image_ids],
                prepared={"image_refs": image_ids, "image_parts": parts}, processor_info={"mode": "custom", "status": "ok"})
        except (KeyError, ValueError, TypeError) as error:
            memory.record(self.name, json.dumps(args), str(error), ok=False, refs=args.get("refs", []))
            return failure(call, "invalid_memory_operation", str(error))


class RecordedCapability:
    """Keep the original desktop/zoom schema and result, adding memory events."""
    def __init__(self, inner):
        self.inner, self.name = inner, inner.name

    def public_schema(self):
        return self.inner.public_schema()

    def invoke(self, call, memory):
        if self.name == "Desktop_Action":
            message = None
            if len(memory.nodes) < 2 or (memory.focus == "task" and call.arguments.get("command") != "DONE") or memory.ref_kinds_read != {"text", "mermaid", "image"}:
                message = "Decompose, focus a subtask, and recall text/Mermaid/image refs first."
            elif memory.nodes[memory.focus]["error_unresolved"]:
                message = "Expand and focus a recovery child before resuming a failed node."
            elif call.arguments.get("command") == "DONE" and any(n["status"] != "done" or not n["verified"] for n in memory.nodes.values()):
                message = "Verify all required subtasks and the root from post-action image refs before DONE."
            if message:
                memory.record(self.name, json.dumps(call.arguments), message, ok=False)
                return failure(call, "memory_precondition", message)
        try:
            with memory.desktop_lock:
                result = self.inner.invoke(call, memory)
        except Exception as error:
            memory.record(self.name, json.dumps(call.arguments), str(error), ok=False)
            if "timeout" in str(error).lower():
                memory.nodes[memory.focus]["status"] = "timeout"
            raise
        memory.record(self.name, json.dumps(call.arguments), json.dumps(compact(result.data or result.error)),
                      images=result.prepared.get("image_refs", []), ok=result.ok)
        return result
