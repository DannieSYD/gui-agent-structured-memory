"""Event-sourced desktop beliefs with exception-only semantic updates.

The v6 evidence validator runs on isolated candidate state. Its accepted changes
are durably journaled before the live projection changes. Desktop actions have a
separate durable intent: replay never repeats external operations.
"""
import base64
import copy
import hashlib
import json
import os
from collections.abc import Mapping

from jsonschema import Draft7Validator, ValidationError

from examples import desktop_task_graph_v6 as previous
from examples.desktop_actions import ArgumentError, compile_action
from examples.desktop_event_log import EventLog, replay
from examples.desktop_structured_memory_v2 import StructuredMemory as VersionedMemory
from openvlharness.capabilities._base import failure
from openvlharness.contracts import VirtualCall
from openvlharness.memory.run_state import MemoryRunState
from openvlharness.memory.store import MemoryStore


SYSTEM_PROMPT = previous.SYSTEM_PROMPT
MEMORY_PROMPT = """
Maintain explicit task beliefs, not a narration of everything on screen.
The program writes events.jsonl; graph.json is only a rebuildable checkpoint.
Use one function per response. Every call supplies a NEW expect describing its
expected observation. node defaults to the current goal. Only submit changes:
graph.nodes for outcome-oriented children; graph.findings for a discrepancy,
failed approach or side effect, with original requirement refs and real image
IDs. A finding creates a required repair branch. Do not create nodes per click.

First Task_Memory decompose declares root requirements using exact original
quotes and source={kind:'text',record_id:'record_0000',field:'input.text'}.
Requirements include id, kind, expectation, scope and verification_mode (visual,
visible_pixels_equal or resource_global). These original obligations are read
only. Task interpretation and semantic coverage remain YOUR responsibility.

Desktop_Action takes explicit steps (click/type/press/hotkey/move/drag/scroll/
wait/key_down/key_up/mouse_down/mouse_up), or control WAIT/DONE/FAIL. Coordinates
are screenshot pixels; type uses the existing ASCII bridge. For any potentially
mutating gesture supply NONEMPTY write_scope using declared resource IDs, or
['*'] if uncertain. Only move/wait can omit it. No automatic GUI side-effect
detector exists: these boundaries remain your conditional declarations.

The next input shows the previous expect next to its actual result/current
screenshot. Compare them. If the outcome matches, proceed without a review
field. If unexpected, submit graph.findings before proceeding. Continuing means
only that no finding was submitted; it NEVER verifies a goal. All writes mark
overlapping claims stale. Identical pixels do not silently revive stale claims.

Task_Memory ops: decompose, focus, recall, inspect, bind_target,
add_tracking_anchors, verify, recover, finish_review. node selects the goal;
recall additionally supplies missing_information and exact refs: text
(record_id,field), mermaid (snapshot_id,node_id), image
(source_image_id,coords:[left,top,right,bottom],padding:0). Image recall uses
original PIXEL coordinates; Zoom uses normalized 0..1000 with padding >=50.
Use actual returned evidence_id values. Old details remain available by recall.

bind_target freezes each requirement's full original visible target and unique
external anchors. Never shrink it or change its baseline after a refusal.
verify/recover supplies claims={requirement_id,assertion,verdict,coverage,basis,
scope,unknowns,evidence:[{evidence_id,view_id,region,observation}]}. Use a LIST of
claims. M is model visual judgment with checked bounds/freshness; P is bounded
pixel equality. Neither proves hidden/global preservation. Native scoring is
post-inference only. Use evidence_recovery; changing words around the same failed
material is not new evidence. A repair needs a corrective action and fresh
same-scope evidence. A child proof never replaces a parent's own full scope.

Finish with Desktop_Action control DONE/FAIL and
finish_review={summary,acknowledge_unverified:true,
stop_reason:'complete'/'evidence_limit'/'capability_limit'/'budget_limit'}.
complete requires every obligation verified. Qualified endings retain explicit
unverified items. No bare final answer bypasses this. All memory operations use
the same primary model turn budget; no auxiliary model or automatic semantic
reviewer exists. Memory recovery never restores the desktop or repeats actions.
"""

LIGHT_GRAPH = {"type": "object", "properties": {
    "nodes": copy.deepcopy(previous.GRAPH["properties"]["nodes"]),
    "findings": copy.deepcopy(previous.GRAPH["properties"]["findings"])},
    "additionalProperties": False}
EXPECT = {"type": "string", "minLength": 3}
SETS = {"ref_kinds_read", "seen_image_ids", "last_input_review_records"}
FIELDS = (
    "nodes", "records", "original_obligations", "focus", "version", "last_event",
    "recalled_refs", "has_initial_crop_read", "ref_kinds_read", "state_version",
    "unknown_epoch", "resource_versions", "image_versions", "evidence",
    "invalidations", "bindings", "last_model_request", "seen_image_ids",
    "desktop_episode_ended", "last_input_review_records", "maximum_primary_requests",
    "finish_receipt", "pending_action", "model_reads",
)


class HistoricalSnapshots(Mapping):
    """Derive historical graphs only when explicitly recalled, never every turn."""

    def __init__(self, memory):
        self.memory = memory

    def __getitem__(self, identity):
        try:
            seq = int(identity.removeprefix("snapshot_"))
            if identity != f"snapshot_{seq:04d}" or not 0 < seq <= self.memory.journal.seq:
                raise ValueError()
        except (ValueError, AttributeError):
            raise KeyError(identity) from None
        state = replay(self.memory.journal.path, through=seq)
        return self.memory._snapshot_from(state, identity)

    def __iter__(self):
        return (f"snapshot_{i:04d}" for i in range(1, self.memory.journal.seq + 1))

    def __len__(self):
        return self.memory.journal.seq


class StructuredMemory(previous.StructuredMemory):
    PROTOCOL_VERSION = "event-belief-graph-v7"

    def __init__(self, directory, *, checkpoint_every=5, context_options=None):
        super().__init__(directory)
        self.pending_action = None
        self._staging = False
        self._image_cache = {}
        self.context_options = context_options or {}
        self.journal = EventLog(directory, checkpoint_every=checkpoint_every)
        self.snapshots = HistoricalSnapshots(self)
        try:
            if self.journal.state:
                self._install(self.journal.state)
        except Exception:
            self.journal.close(checkpoint=False)
            raise

    def close(self):
        self.journal.close()

    def _export(self):
        state = {k: sorted(getattr(self, k)) if k in SETS else copy.deepcopy(getattr(self, k))
                 for k in FIELDS}
        registry = {}
        image_directory = self.journal.directory / "screenshots"
        image_directory.mkdir(exist_ok=True)
        for key, meta in self.state.images.registry.items():
            entry = copy.deepcopy(meta)
            if isinstance(entry.get("aliases"), set):
                entry["aliases"] = sorted(entry["aliases"])
            url = entry.pop("data_url")
            prefix, encoded = url.split(",", 1)
            raw = base64.b64decode(encoded, validate=True)
            digest = hashlib.sha256(raw).hexdigest()
            path = image_directory / (digest + ".image")
            if not path.exists():
                temporary = path.with_suffix(".tmp")
                with temporary.open("wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(path)
                descriptor = os.open(image_directory, os.O_RDONLY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            elif digest not in self._image_cache and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError("Existing screenshot artifact hash mismatch")
            entry["artifact"] = {"file": "screenshots/" + path.name, "sha256": digest,
                                 "prefix": prefix}
            registry[key] = entry
            self._image_cache[digest] = url
        state["images"] = {"registry": registry,
                           "aliases": copy.deepcopy(self.state.images.alias_to_ref),
                           "counter": self.state.images.tool_generated_counter}
        return state

    def _install(self, state):
        for key in FIELDS:
            value = copy.deepcopy(state[key])
            setattr(self, key, set(value) if key in SETS else value)
        self.state = MemoryRunState()
        for key, meta in state["images"]["registry"].items():
            entry = copy.deepcopy(meta)
            if "aliases" in entry:
                entry["aliases"] = set(entry["aliases"])
            artifact = entry.pop("artifact")
            digest = artifact["sha256"]
            if digest not in self._image_cache:
                path = self.journal.directory / artifact["file"]
                if path.parent != self.journal.directory / "screenshots":
                    raise ValueError("Invalid screenshot artifact path")
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("Screenshot artifact hash mismatch")
                self._image_cache[digest] = artifact["prefix"] + "," + base64.b64encode(raw).decode()
            entry["data_url"] = self._image_cache[digest]
            self.state.images.registry[key] = entry
            self.state.images.url_to_ref[entry["data_url"]] = key
        self.state.images.alias_to_ref = copy.deepcopy(state["images"]["aliases"])
        self.state.images.tool_generated_counter = state["images"]["counter"]
        self.last_snapshot = f"snapshot_{self.journal.seq:04d}"
        self.snapshots = HistoricalSnapshots(self)

    def _run(self, kind, data, operation):
        if self._staging:
            return operation(self)
        candidate = copy.copy(self)
        if self.journal.state:
            candidate._install(self.journal.state)
        else:
            for key in FIELDS:
                setattr(candidate, key, copy.deepcopy(getattr(self, key)))
            candidate.state = copy.deepcopy(self.state)
        candidate._staging = True
        candidate._decisions = []
        candidate._pending_graph_events = None
        candidate.snapshots = HistoricalSnapshots(candidate)
        candidate.directory = self.journal.directory / "derived"
        candidate.directory.mkdir(exist_ok=True)
        result = operation(candidate)
        after = candidate._export()
        self.journal.append(kind, node=candidate.focus,
                            data={**copy.deepcopy(data), "decisions": candidate._decisions}, after=after)
        self._install(self.journal.state)
        return result

    def event(self, kind, **data):
        if self._staging:
            self._decisions.append({"event": kind, **copy.deepcopy(data)})

    def _snapshot_from(self, state, identity):
        renderer = copy.copy(self)
        renderer.nodes = state["nodes"]
        return {"id": identity, "nodes": copy.deepcopy(state["nodes"]),
                "focus": state["focus"], "mermaid": renderer.mermaid(),
                "state_version": state["state_version"], "protocol": self.PROTOCOL_VERSION}

    def snapshot(self):
        seq = self.journal.seq + int(self._staging)
        return self._snapshot_from({"nodes": self.nodes, "focus": self.focus,
                                    "state_version": self.state_version}, f"snapshot_{seq:04d}")

    def start(self, question):
        if self.journal.seq:
            raise ValueError("Episode already exists; restore it without calling start again")
        self._run("episode_start", {}, lambda m: VersionedMemory.start(m, question))
        return self.build_environment_update()

    def build_environment_update(self, *, successful=True):
        base = MemoryStore.build_environment_update(self, successful=successful)
        return base

    def record(self, tool, input_text, output_text, *, images=(), **kwargs):
        def operation(m):
            key = f"record_{len(m.records):04d}"
            target = kwargs.get("target_node") or m.focus
            node = m.nodes[target]
            args = json.loads(input_text) if tool in {"Desktop_Action", "Zoom_In_Tool", "Task_Memory"} else {}
            terminal = tool == "Desktop_Action" and args.get("command") in {"DONE", "FAIL"}
            record = {"id": key, "node": target, "tool": tool, "ok": kwargs.get("ok", True),
                      "error_kind": kwargs.get("error_kind"), "state_version": m.state_version,
                      "expect": node.get("plan", {}).get("expected_observation"),
                      "write_scope": list(node.get("effects", [])) if tool == "Desktop_Action" else [],
                      "input": {"text": input_text, "images": [], "refs": kwargs.get("refs", [])},
                      "output": {"text": output_text, "images": list(images), "mermaid": m.snapshot()["id"]}}
            m.records[key] = record
            m.last_event = key
            m.version += 1
            node["io_refs"].append(key)
            if tool in {"Desktop_Action", "Zoom_In_Tool"} and not terminal:
                node["pending_io"] = key
                node.setdefault("attempts", []).append(key)
                corrective = (not m.allows_blocked_navigation(args)
                              and any(s["op"] not in {"move", "wait"} for s in args.get("steps", [])))
                if tool == "Desktop_Action" and record["ok"] and corrective and not m.preserves_content(args):
                    node["last_edit_version"] = m.state_version
            if tool == "Task_Memory" and args.get("op") == "recall" and record["ok"]:
                node["evidence_refs"].extend(x["evidence_id"] for x in json.loads(output_text).get("resolved_refs", [])
                                             if x.get("evidence_id") and x["evidence_id"] not in node["evidence_refs"])
            return record
        return self._run("tool_result", {"tool": tool}, operation)

    def decompose(self, nodes):
        return self._run("spec", {"nodes": nodes}, lambda m: previous.StructuredMemory.decompose(m, nodes))

    def resolve_refs(self, refs):
        return self._run("recall", {"refs": refs}, lambda m: previous.StructuredMemory.resolve_refs(m, refs))

    def register_image(self, data_url, **kwargs):
        return self._run("image_registered", {}, lambda m: VersionedMemory.register_image(m, data_url, **kwargs))

    def capture_image(self, image_id, origin):
        # Fresh captures never revive stale semantic claims without an assessment.
        return self._run("image_capture", {"image_id": image_id, "origin": origin},
                         lambda m: VersionedMemory.capture_image(m, image_id, origin))

    def bind_target(self, *args, **kwargs):
        return self._run("target_bound", {}, lambda m: previous.StructuredMemory.bind_target(m, *args, **kwargs))

    def verify(self, node, claims, **kwargs):
        return self._run("claim", {"node": node, "claims": claims},
                         lambda m: previous.StructuredMemory.verify(m, node, claims, **kwargs))

    def action_changed(self, **kwargs):
        return self._run("claims_stale", kwargs, lambda m: previous.StructuredMemory.action_changed(m, **kwargs))

    def invalidate(self, affected, reason):
        def operation(m):
            previous.StructuredMemory.invalidate(m, affected, reason)
            for node in m.nodes.values():
                if not node["verified"] and node.get("resolved_by"):
                    node.setdefault("resolution_history", []).append(node["resolved_by"])
                    node["resolved_by"] = None
        return self._run("claims_stale", {"reason": reason}, operation)

    def observe_assistant_turn(self, number, text, calls):
        # Raw prose is archived, not promoted to a semantic finding or pinned belief.
        return self._run("model_output", {"text": text, "calls": calls},
                         lambda m: setattr(m, "last_model_request", number))

    def prepare(self, tool, arguments):
        graph = arguments.get("graph", {})
        kind = "finding" if graph.get("findings") else "node_create" if graph.get("nodes") else "intent"
        if tool == "Task_Memory" and arguments["op"] == "decompose":
            kind = "spec"

        def operation(m):
            if tool == "Desktop_Action" and m.desktop_episode_ended:
                raise ValueError("The desktop episode has already ended")
            if tool == "Desktop_Action" and m.pending_action:
                raise ValueError("An interrupted action is unresolved; observe/reconcile the real desktop before another action")
            node = arguments.get("node", m.focus)
            declared = {n["id"] for n in graph.get("nodes", []) + graph.get("findings", [])}
            if node not in m.nodes and node not in declared:
                raise ValueError("Unknown goal node")
            if (tool == "Desktop_Action" and node in m.nodes
                    and m.nodes[node]["error_unresolved"]
                    and arguments.get("control") not in {"DONE", "FAIL"}):
                raise ValueError("Resolve execution uncertainty with fresh evidence or work on a repair child")
            pending = [n["pending_io"] for n in m.nodes.values() if n["pending_io"]]
            # A result must actually have been included in input before implicit review.
            unseen = set(pending) - m.last_input_review_records
            if unseen and tool == "Desktop_Action":
                raise ValueError("Receive the prior result in model input before another desktop action")
            review = None
            if pending and not unseen:
                review = {"record_id": "latest", "assessment": "contradiction" if graph.get("findings") else "uncertain",
                          "explanation": "Compared the previous expect and supplied result; no claim is inferred from continuing"}
            plan = {"next_step": "Execute " + tool + " " + arguments.get("op", "operation"),
                    "expected_observation": arguments["expect"],
                    "missing_information": arguments.get("missing_information", []),
                    "requirement_refs": [], "effects": arguments.get("write_scope", [])}
            internal = {**copy.deepcopy(graph), "focus": node, "plan": plan}
            if review:
                internal["review"] = review
            args = {k: v for k, v in arguments.items() if k not in {"node", "expect", "write_scope", "graph", "missing_information"}}
            if tool == "Desktop_Action":
                args = {"command": compile_action({k: args[k] for k in ("steps", "control") if k in args}, m),
                        "_view_navigation": m.allows_blocked_navigation(arguments)}
            elif tool == "Task_Memory":
                args["node_id"] = node
            previous.StructuredMemory.apply_graph(m, internal, tool, args)
        return self._run(kind, {"tool": tool, "annotations": arguments}, operation)

    def begin_action(self, tool, arguments):
        def operation(m):
            if m.pending_action:
                raise ValueError("Previous action intent has no reconciled outcome")
            m.pending_action = {"id": f"action_{m.journal.seq + 1:04d}", "tool": tool,
                                "node": m.focus, "expect": arguments["expect"],
                                "arguments": copy.deepcopy(arguments)}
        return self._run("action_intent", {"tool": tool}, operation)

    def preserves_content(self, arguments):
        return False

    def allows_blocked_navigation(self, arguments):
        return False

    def observed_navigation_preserves_content(self, arguments, result):
        return False

    def end_action(self, tool, arguments, result=None, *, error=None):
        def operation(m):
            terminal = arguments.get("control") in {"DONE", "FAIL"}
            ok = result is not None and result.ok
            code = (result.error or {}).get("code") if result is not None else None
            known_refusal = code in {"invalid_tool_arguments", "invalid_arguments", "schema_validation_error", "episode_finished"}
            if tool == "Desktop_Action" and not terminal and not known_refusal:
                if ok and m.observed_navigation_preserves_content(arguments, result):
                    m.nodes[m.focus]["effects"] = []
                    m.event("content_verification_preserved", observation="editor_document_unchanged")
                elif ok and m.preserves_content(arguments):
                    m.event("content_verification_preserved", sheet_navigation=arguments.get("sheet_navigation", False))
                else:
                    m.action_changed(uncertain=not ok)
            images = result.prepared.get("image_refs", []) if result is not None else []
            if tool == "Desktop_Action":
                for image in images:
                    m.capture_image(image, "Desktop_Action")
            elif images:
                from examples.desktop_graph_v7_context import capture_zoom
                capture_zoom(m, arguments, images)
            encoded = {"command": arguments["control"]} if terminal else arguments
            m.record(tool, json.dumps(encoded), json.dumps(result.data or result.error) if result is not None else str(error),
                     images=images, ok=ok, error_kind="execution_uncertain" if not ok and not known_refusal else None)
            if terminal and ok:
                m.desktop_episode_ended = True
            m.pending_action = None
            m.reconcile()
        return self._run("action" if tool == "Desktop_Action" else "observation", {"tool": tool}, operation)

    def reconcile_interrupted_action(self, data_url, resolution):
        """Caller supplies a real new capture; never execute or retry the old intent."""
        if not self.pending_action or not resolution.strip():
            raise ValueError("An interrupted intent and explicit reconciliation are required")
        def operation(m):
            m.action_changed(uncertain=True)
            image = m.register_image(data_url, provenance="actual desktop after interrupted action")
            m.capture_image(image, "Desktop_Action")
            m.record("Interrupted_Action", resolution, "Desktop inspected; claims remain unverified", images=[image])
            m.pending_action = None
            return image
        return self._run("action_reconciled", {"resolution": resolution}, operation)

    def finish_review(self, summary, acknowledge_unverified):
        return self._run("finish_review", {"summary": summary},
                         lambda m: previous.StructuredMemory.finish_review(m, summary, acknowledge_unverified))

    def mark_input(self, number, image_ids, pending_records, receipt=None):
        def operation(m):
            m.last_model_request = number
            m.seen_image_ids.update(image_ids)
            m.last_input_review_records = set(pending_records)
            if receipt is not None:
                m.model_reads.append({"request": number, "snapshot_ids": receipt["snapshot_markers"],
                                      "latest_snapshot_in_model_input": receipt["snapshot_markers"][-1],
                                      "model_view_sha256": receipt["current_view"]["sha256"]})
        return self._run("input_presented", {"request": number}, operation)

    def note_model_request(self, payload, number):
        from examples.desktop_graph_v7_context import GraphWorkingContext
        self._run("request_started", {"request": number}, lambda m: setattr(m, "last_model_request", number))
        payload["parallel_tool_calls"] = False
        context = GraphWorkingContext(self, self.journal.directory / "context_audit", **self.context_options)
        compiled, _ = context.compile(payload, number)
        payload.clear()
        payload.update(compiled)


def schema_with_annotations(schema):
    schema = copy.deepcopy(schema)
    params = schema["function"]["parameters"]
    params["properties"].update(node={"type": "string"}, expect=EXPECT, graph=LIGHT_GRAPH)
    params["required"] = [k for k in params.get("required", []) if k != "graph"] + ["expect"]
    return schema


class RecordedCapability:
    def __init__(self, inner):
        self.inner, self.name = inner, inner.name

    def public_schema(self):
        schema = schema_with_annotations(previous.RecordedCapability(self.inner).public_schema())
        params = schema["function"]["parameters"]
        if self.name == "Desktop_Action":
            params["properties"]["write_scope"] = {"type": "array", "items": {"type": "string", "minLength": 1}, "minItems": 1, "uniqueItems": True}
        return schema

    def preflight(self, call, memory):
        try:
            Draft7Validator(self.public_schema()["function"]["parameters"]).validate(call.arguments)
            args = call.arguments
            if self.name == "Desktop_Action":
                compile_action({k: args[k] for k in ("steps", "control") if k in args}, memory)
                mutating = any(s["op"] not in {"move", "wait"} for s in args.get("steps", []))
                if (mutating and not args.get("write_scope") and not memory.preserves_content(args)
                        and not memory.allows_blocked_navigation(args)):
                    raise ArgumentError("write_scope", "a potentially mutating gesture requires declared scopes or ['*']")
            elif self.name == "Zoom_In_Tool":
                legacy = {k: v for k, v in args.items() if k not in {"node", "expect", "graph"}}
                error = previous.RecordedCapability(self.inner).preflight(VirtualCall(call.call_id, self.name, legacy), memory)
                if error:
                    raise error
        except (ValidationError, ValueError, TypeError, KeyError) as error:
            return error
        return None

    def execute_inner(self, call, memory, arguments):
        return self.inner.invoke(call, memory)

    def invoke(self, call, memory):
        error = self.preflight(call, memory)
        if error:
            return previous.preflight_failure(memory, call, error)
        args = call.arguments
        try:
            memory.prepare(self.name, args)
        except (ValidationError, ValueError, KeyError, TypeError) as error:
            return previous.preflight_failure(memory, call, error, "graph_consistency_rejected")
        if args.get("control") in {"DONE", "FAIL"}:
            finish = args["finish_review"]
            def review(m):
                m.nodes[m.focus]["plan"]["stop_reason"] = finish["stop_reason"]
                return previous.StructuredMemory.finish_review(m, finish["summary"], finish["acknowledge_unverified"])
            try:
                memory._run("finish_review", finish, review)
            except ValueError as error:
                return failure(call, "finish_review_rejected", str(error), details={"graph_committed": True, "operation_executed": False})
        memory.begin_action(self.name, args)
        legacy = ({"command": compile_action({k: args[k] for k in ("steps", "control") if k in args}, memory)}
                  if self.name == "Desktop_Action" else
                  {k: v for k, v in args.items() if k not in {"node", "expect", "graph"}})
        try:
            with memory.desktop_lock:
                result = self.execute_inner(VirtualCall(call.call_id, self.name, legacy), memory, args)
        except Exception as error:
            memory.end_action(self.name, args, error=error)
            raise
        memory.end_action(self.name, args, result)
        result.payload["commit"] = {"graph_committed": True, "outcome_recorded": True,
                                    "goal_verified": memory.nodes[memory.focus]["verified"]}
        return result


class TaskMemoryCapability:
    name = "Task_Memory"

    def public_schema(self):
        schema = schema_with_annotations(previous.TaskMemoryCapability().public_schema())
        params = schema["function"]["parameters"]
        params["properties"].pop("node_id", None)
        params["properties"]["missing_information"] = {"type": "array", "items": EXPECT, "minItems": 1}
        def remove_node_requirement(value):
            if isinstance(value, dict):
                if "required" in value:
                    value["required"] = [k for k in value["required"] if k != "node_id"]
                for item in value.values():
                    remove_node_requirement(item)
            elif isinstance(value, list):
                for item in value:
                    remove_node_requirement(item)
        # Only operation conditions change; node_id inside Mermaid refs stays required.
        remove_node_requirement(params.get("allOf", []))
        return schema

    def preflight(self, call, memory):
        try:
            Draft7Validator(self.public_schema()["function"]["parameters"]).validate(call.arguments)
            if call.arguments["op"] == "recall" and not call.arguments.get("missing_information"):
                raise ArgumentError("missing_information", "state what this recall must resolve")
        except (ValidationError, ValueError, KeyError, TypeError) as error:
            return error
        return None

    def legacy_arguments(self, memory, arguments, node):
        legacy = {k: v for k, v in arguments.items() if k not in {"node", "expect", "graph", "missing_information"}}
        return {**legacy, "node_id": node}

    def invoke(self, call, memory):
        error = self.preflight(call, memory)
        if error:
            return previous.preflight_failure(memory, call, error)
        args = call.arguments
        node, op = args.get("node", memory.focus), args["op"]
        def operation(m):
            m.prepare(self.name, args)
            # The old evidence machinery sees only the adapter's explicit full
            # plan, never a model-generated patch or an automatic positive review.
            legacy = self.legacy_arguments(m, args, node)
            capability = previous.TaskMemoryCapability()
            # Its invoke repeats graph preparation; omit that wrapper and execute
            # the validated operation with a no-op prepare on this candidate only.
            m.apply_graph = lambda *unused: None
            return capability.invoke(VirtualCall(call.call_id, self.name, legacy), m)
        try:
            graph = args.get("graph", {})
            kind = ("finding" if graph.get("findings") else "node_create" if graph.get("nodes")
                    else "claim" if op in {"verify", "recover"} else "spec" if op == "decompose"
                    else op if op in {"recall", "finish_review"} else "memory_operation")
            result = memory._run(kind,
                                 {"operation": op, "arguments": args}, operation)
        except (ValidationError, ValueError, KeyError, TypeError) as error:
            return previous.preflight_failure(memory, call, error, "graph_consistency_rejected")
        if result.ok:
            result.data["snapshot_id"] = memory.last_snapshot
        return result


def protocol(*, maximum_primary_requests, context_options=None):
    """Explicit runner configuration; constructing it starts no jobs or requests."""
    from types import SimpleNamespace
    if type(maximum_primary_requests) is not int or maximum_primary_requests < 1:
        raise ValueError("maximum_primary_requests must be a positive integer")

    class ConfiguredMemory(StructuredMemory):
        def __init__(self, directory):
            super().__init__(directory, context_options=context_options)
            if self.journal.seq and self.maximum_primary_requests != maximum_primary_requests:
                self.journal.close(checkpoint=False)
                raise ValueError("Restored episode has a different primary request budget")
            self.maximum_primary_requests = maximum_primary_requests

    return SimpleNamespace(StructuredMemory=ConfiguredMemory, RecordedCapability=RecordedCapability,
                           TaskMemoryCapability=TaskMemoryCapability,
                           SYSTEM_PROMPT=SYSTEM_PROMPT, MEMORY_PROMPT=MEMORY_PROMPT)
