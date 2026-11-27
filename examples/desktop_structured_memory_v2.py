"""Generic goal/claim/evidence memory; no task, application or evaluator logic.

Semantic relevance remains a model judgment. The runtime checks provenance,
spatial bounds, declared coverage, state versions and transactional operations;
none of these checks turns self-observation into an independent oracle.
"""
import copy
import base64
import hashlib
import io
import json
import time

from jsonschema import Draft7Validator, ValidationError
from PIL import Image

from examples.desktop_structured_memory import StructuredMemory as ReferenceMemory
from examples.desktop_structured_memory import append_json, compact
from openvlharness.capabilities._base import failure
from openvlharness.contracts import ArtifactRef, CapabilityResult
from openvlharness.memory.store import MemoryStore


MEMORY_PROMPT = """
Issue one function call per turn. Use Task_Memory to maintain the actual task,
not just an action plan. Decompose and focus before acting, and first recall
the original task text, a Mermaid node and an image crop. Image refs use exact
image IDs, ORIGINAL SCREENSHOT PIXELS and pixel padding; text refs use record,
field and character range. Read subsequent memory updates and tool feedback.

For each task node, requirements specify id, kind=outcome or preservation,
source (a text ref to record_0000 input.text), exact original quote,
expectation (the observable final result), and scope (stable object/resource
identifiers). Include preservation constraints as separate requirements.
Re-check the original request rather than declaring your chosen method to be
the goal. When there are non-equivalent interpretations, record ambiguities:
question, alternatives (distinct final states), status=resolved/unresolved,
resolution and rationale. Compare their final states against the quoted goal;
do not quietly assume that a successfully executed plan satisfies the request.
This process cannot guarantee that natural-language ambiguity is eliminated.

Node effects lists the resource scope identifiers that its desktop actions
can change. Default ["*"] means unknown effects. Use narrower scopes only when
you can justify boundaries, and reuse identifiers for shared state. These are
model declarations, not independently audited mutation footprints. Actions
invalidate affected proofs, ancestors and dependent work; recall/zoom do not.
Verification is bound to resource versions, not permanently true once done.

recall returns stable evidence IDs with source, pixels, time and state version.
verify takes per-requirement claims: requirement_id, assertion, verdict
(supported/contradicted/unknown/insufficient_evidence), coverage (full/partial/
unknown), basis (model_visual/model_inference), scope, unknowns and evidence.
Each evidence link has evidence_id, observation, scope, and region (original
screenshot pixel box for image evidence, contained in the actual recalled
crop). Explicitly connect each assertion to what you actually observed and
which objects/ranges it covers. A valid crop does not prove unrelated claims.
Do not describe information outside the inspected region as observed. If
evidence is missing, partial, stale or inferred, keep the claim unconfirmed;
recall more evidence or refine it. Repeated refs to one source/region are one
observation, not independent verification. All semantic support is YOUR model
judgment; never call it externally verified.

Protocol/argument/precondition errors are retryable transactions and do not
change task facts: correct the arguments, do not create recovery children for
bookkeeping. Execution errors can leave state uncertain; inspect and repair
the relevant work, then recover using current claims and a resolution note.
Recovery children are optional. Parent verification needs current verified
children; an aggregate node may use no own claims and give a coverage_review
against the original request plus uncovered_requirements (empty only when you
have checked every requirement). Unresolved ambiguities prevent completion.
Only current model-observed proofs render a model checkmark. Save and inspect
required outputs before DONE. Do not access graders, references or answers.
"""


REF_SCHEMA = {"type": "object", "properties": {
    "kind": {"enum": ["text", "mermaid", "image"]}, "record_id": {"type": "string"},
    "field": {"enum": ["input.text", "output.text"]}, "start": {"type": "integer"}, "end": {"type": "integer"},
    "snapshot_id": {"type": "string"}, "node_id": {"type": "string"}, "source_image_id": {"type": "string"},
    "coords": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4},
    "padding": {"type": "integer", "minimum": 0, "maximum": 500}}, "required": ["kind"], "additionalProperties": False}
STRINGS = {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True}
REGION = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}
REQUIREMENT = {"type": "object", "properties": {
    "id": {"type": "string", "minLength": 1}, "kind": {"enum": ["outcome", "preservation"]},
    "source": REF_SCHEMA, "quote": {"type": "string", "minLength": 1},
    "expectation": {"type": "string", "minLength": 3}, "scope": {**STRINGS, "minItems": 1}},
    "required": ["id", "kind", "source", "quote", "expectation", "scope"], "additionalProperties": False}
AMBIGUITY = {"type": "object", "properties": {
    "question": {"type": "string"}, "alternatives": {**STRINGS, "minItems": 2},
    "status": {"enum": ["resolved", "unresolved"]}, "resolution": {"type": "string"}, "rationale": {"type": "string"}},
    "required": ["question", "alternatives", "status"], "additionalProperties": False}
LINK = {"type": "object", "properties": {"evidence_id": {"type": "string"},
    "observation": {"type": "string", "minLength": 3}, "scope": {**STRINGS, "minItems": 1}, "region": REGION},
    "required": ["evidence_id", "observation", "scope"], "additionalProperties": False}
CLAIM = {"type": "object", "properties": {
    "requirement_id": {"type": "string"}, "assertion": {"type": "string", "minLength": 3},
    "verdict": {"enum": ["supported", "contradicted", "unknown", "insufficient_evidence"]},
    "coverage": {"enum": ["full", "partial", "unknown"]}, "basis": {"enum": ["model_visual", "model_inference"]},
    "scope": STRINGS, "unknowns": STRINGS, "evidence": {"type": "array", "items": LINK}},
    "required": ["requirement_id", "assertion", "verdict", "coverage", "basis", "scope", "unknowns", "evidence"],
    "additionalProperties": False}
NODE = {"type": "object", "properties": {
    "id": {"type": "string"}, "parent": {"type": ["string", "null"]}, "label": {"type": "string"},
    "depends_on": STRINGS, "execution": {"enum": ["serial", "parallel"]},
    "requirements": {"type": "array", "items": REQUIREMENT}, "effects": {**STRINGS, "minItems": 1},
    "ambiguities": {"type": "array", "items": AMBIGUITY}}, "required": ["id"], "additionalProperties": False}
PARAMETERS = {"type": "object", "properties": {
    "op": {"enum": ["decompose", "focus", "recall", "verify", "recover", "inspect"]},
    "node_id": {"type": "string"}, "nodes": {"type": "array", "items": NODE, "minItems": 1},
    "refs": {"type": "array", "items": REF_SCHEMA, "minItems": 1},
    "claims": {"type": "array", "items": CLAIM}, "resolution": {"type": "string"},
    "coverage_review": {"type": "string"}, "uncovered_requirements": STRINGS},
    "required": ["op"], "additionalProperties": False}


class StructuredMemory(ReferenceMemory):
    PROTOCOL_VERSION = 'goal-claim-evidence-v2'
    VERIFY_ROOT_COVERAGE = False

    def __init__(self, directory):
        super().__init__(directory)
        self.state_version = 0
        self.unknown_epoch = 0
        self.resource_versions = {}
        self.image_versions = {}
        self.evidence = {}
        self.invalidations = []

    def mermaid(self):
        rendered = super().mermaid()
        for key, node in self.nodes.items():
            native = node.get('native_verification', {})
            kind = 'N' if native.get('score') == 1 and native.get('after_inference_only') else 'M'
            rendered = rendered.replace(f'✅ {key}:', f'✅{kind} {key}:')
        return rendered + '\n  %% M = current model-observed proof; N = native whole-task grade after inference'

    @staticmethod
    def blank_node(key, parent="task"):
        return {"id": key, "parent": parent, "label": key, "status": "pending", "verified": False,
                "error_unresolved": False, "depends_on": [], "execution": "serial", "requirements": [],
                "effects": ["*"], "ambiguities": [], "verification_history": []}

    def start(self, question):
        MemoryStore.start(self, question)
        self.nodes = {"task": self.blank_node("task", None)}
        self.nodes["task"]["label"] = "Complete the original request"
        text = "\n".join(item.get("value", "") for item in question if item.get("type") == "text")
        for image in self.state.images.registry:
            self.capture_image(image, "initial")
        self.record("initial", text, "Initial observation", images=list(self.state.images.registry))
        return self.build_environment_update()

    def capture_image(self, image_id, origin):
        self.image_versions[image_id] = {"state_version": self.state_version, "unknown_epoch": self.unknown_epoch,
            "resources": copy.deepcopy(self.resource_versions), "captured_at_epoch": time.time(), "origin": origin,
            "root_image_id": image_id, "offset": [0, 0]}

    def register_image(self, data_url, *, aliases=(), provenance="runtime"):
        # Identical pixels at different times are different observations. Native
        # byte dedup would otherwise silently refresh an old image's state version.
        if isinstance(data_url, str):
            self.state.images.url_to_ref.pop(data_url.strip(), None)
        return super().register_image(data_url, aliases=aliases, provenance=provenance)

    def snapshot(self):
        key = f"snapshot_{self.version:04d}"
        if key in self.snapshots:
            return self.snapshots[key]
        value = {"id": key, "version": self.version, "protocol": self.PROTOCOL_VERSION, "focus": self.focus,
            "nodes": copy.deepcopy(self.nodes), "mermaid": self.mermaid(), "last_record": self.last_event,
            "state_version": self.state_version, "unknown_epoch": self.unknown_epoch,
            "resource_versions": copy.deepcopy(self.resource_versions), "image_ids": list(self.image_versions),
            "evidence_ids": list(self.evidence), "completion_provenance": "model visual judgment; not an independent oracle"}
        self.snapshots[key] = value
        (self.directory / (key + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2))
        (self.directory / (key + ".mmd")).write_text(value["mermaid"])
        self.last_snapshot = key
        return value

    def record(self, tool, input_text, output_text, *, images=(), ok=True, refs=None,
               target_node=None, error_kind=None, retryable=False):
        key, prior = f"record_{len(self.records):04d}", self.last_snapshot
        target = self.focus if target_node is None and tool != "Task_Memory" else target_node
        previous = next((r["output"]["images"] for r in reversed(list(self.records.values())) if r["output"]["images"]), list(images))
        record = {"id": key, "node": target, "tool": tool, "ok": ok, "error_kind": error_kind,
            "retryable": retryable, "state_version": self.state_version,
            "input": {"text": input_text, "images": previous, "mermaid": prior, "refs": copy.deepcopy(refs or [])},
            "output": {"text": output_text, "images": list(images), "mermaid": None, "refs": []}}
        if self.last_event:
            record["input"]["refs"].append({"kind": "text", "record_id": self.last_event, "field": "output.text"})
        if prior and target in self.snapshots[prior]["nodes"]:
            record["input"]["refs"].append({"kind": "mermaid", "snapshot_id": prior, "node_id": target})
        self.records[key] = record
        self.last_event = key
        # Recording a protocol error deliberately does not mutate any task fact.
        self.version += 1
        record["output"]["mermaid"] = self.snapshot()["id"]
        append_json(self.directory / "records.jsonl", record)
        return record

    def build_environment_update(self, *, successful=True):
        base = MemoryStore.build_environment_update(self, successful=successful)
        if not self.nodes:
            return base
        snapshot = self.snapshot()
        view = copy.deepcopy(snapshot)
        # Prior proof histories stay addressable on disk; requests receive current facts.
        for node in view["nodes"].values():
            node.pop("verification_history", None)
        view["evidence"] = copy.deepcopy(self.evidence)
        rendered = json.dumps({"snapshot": view, "recent_records": list(self.records.values())[-2:]}, ensure_ascii=False)
        (self.directory / f"model-view-{snapshot['id']}.json").write_text(rendered)
        parts = base["content"] if base else []
        if isinstance(parts, str):
            parts = [{"type": "text", "text": parts}]
        text = f'<structured-memory snapshot="{snapshot["id"]}">\n{rendered}\n</structured-memory>'
        return {"role": "user", "content": [*parts, {"type": "text", "text": text}]}

    def note_model_request(self, payload, request_number):
        super().note_model_request(payload, request_number)
        receipt = self.model_reads[-1]
        if receipt["latest_snapshot_in_model_input"]:
            key = receipt["latest_snapshot_in_model_input"]
            receipt["model_view_sha256"] = hashlib.sha256((self.directory / f"model-view-{key}.json").read_bytes()).hexdigest()
            receipt["view_excludes_old_verification_history"] = True
        # This separate receipt adds the exact rendered-view hash to the base snapshot receipt.
        append_json(self.directory / "model_view_reads.jsonl", receipt)

    def original_quote(self, requirement):
        ref = requirement["source"]
        if ref.get("kind") != "text" or ref.get("record_id") != "record_0000" or ref.get("field") != "input.text":
            raise ValueError("Requirement source must reference the original record_0000 input.text")
        text = self.records["record_0000"]["input"]["text"]
        start, end = ref.get("start", 0), ref.get("end", len(text))
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(text):
            raise ValueError("Invalid original requirement character range")
        if requirement["quote"] not in text[start:end]:
            raise ValueError("Requirement quote is not present in its original source range")

    def decompose(self, changes):
        # Reuse the v1 cycle checks on a private candidate, never on live facts.
        old = self.nodes
        candidate = copy.deepcopy(old)
        for change in changes:
            key = change["id"]
            candidate.setdefault(key, self.blank_node(key))
        try:
            self.nodes = candidate
            super().decompose([{k: v for k, v in change.items() if k in {"id", "parent", "label", "depends_on", "execution"}} for change in changes])
            candidate = self.nodes
        finally:
            self.nodes = old
        for change in changes:
            node = candidate[change["id"]]
            for field in ("requirements", "effects", "ambiguities"):
                if field in change:
                    node[field] = copy.deepcopy(change[field])
            ids = [r["id"] for r in node["requirements"]]
            if len(ids) != len(set(ids)):
                raise ValueError("Requirement IDs must be unique within a node")
            for requirement in node["requirements"]:
                self.original_quote(requirement)
            for ambiguity in node["ambiguities"]:
                if ambiguity["status"] == "resolved" and not (ambiguity.get("resolution") and ambiguity.get("rationale")):
                    raise ValueError("A resolved ambiguity needs a resolution and final-state rationale")
            node.update(status="unconfirmed", verified=False)
        known_scopes = {scope for node in candidate.values() for req in node['requirements'] for scope in req['scope']}
        if any(scope != '*' and scope not in known_scopes for node in candidate.values() for scope in node['effects']):
            raise ValueError('Effect scopes must use declared requirement scope identifiers or *')
        def completion_acyclic(key, stack):
            if key in stack:
                raise ValueError('Completion/dependency cycle')
            prerequisites = candidate[key]['depends_on'] + [k for k, n in candidate.items() if n['parent'] == key]
            for prerequisite in prerequisites:
                completion_acyclic(prerequisite, stack | {key})
        for key in candidate:
            completion_acyclic(key, set())
        self.nodes = candidate
        for node in candidate.values():
            for req in node["requirements"]:
                for scope in req["scope"]:
                    self.resource_versions.setdefault(scope, 0)
        affected = {change['id'] for change in changes}
        while True:
            expanded = affected | {key for key, node in candidate.items() if node['parent'] in affected}
            if expanded == affected:
                break
            affected = expanded
        self.invalidate(affected, "goal/dependency revision")

    def invalidate(self, affected, reason):
        affected = set(affected)
        while True:
            more = {node["parent"] for key, node in self.nodes.items() if key in affected and node["parent"]}
            more.update(key for key, node in self.nodes.items() if set(node["depends_on"]) & affected)
            expanded = affected | more
            if expanded == affected:
                break
            affected = expanded
        for key in affected:
            node = self.nodes[key]
            if node.get("verification"):
                node["verification_history"].append({**copy.deepcopy(node.pop("verification")), "invalidated_by": reason})
            if node["status"] != "error":
                node["status"] = "unconfirmed"
            node["verified"] = False
        event = {"state_version": self.state_version, "nodes": sorted(affected), "reason": reason}
        self.invalidations.append(event)
        append_json(self.directory / "invalidations.jsonl", event)

    def action_changed(self, *, uncertain=False):
        self.state_version += 1
        self.resource_versions['*'] = self.state_version
        effects = ["*"] if uncertain else self.nodes[self.focus]["effects"]
        if "*" in effects:
            self.unknown_epoch += 1
            affected = set(self.nodes)
        else:
            for scope in effects:
                self.resource_versions[scope] = self.resource_versions.get(scope, 0) + 1
            affected = {key for key, node in self.nodes.items()
                        if any("*" in req["scope"] or set(req["scope"]) & set(effects) for req in node["requirements"])}
            affected.add(self.focus)
        self.invalidate(affected, "uncertain execution" if uncertain else "desktop action: " + ", ".join(effects))
        if uncertain:
            self.nodes[self.focus].update(status="error", verified=False, error_unresolved=True)

    def resolve_refs(self, refs):
        # Validate the entire batch before v1 writes any crop or read sidecar.
        for ref in refs:
            if ref["kind"] == "image":
                source = ref["source_image_id"]
                if source not in self.state.images.registry or source not in self.image_versions:
                    raise ValueError("Unknown image source/version; no fallback or guessed provenance")
                with Image.open(io.BytesIO(base64.b64decode(self.state.images.registry[source]["data_url"].split(",", 1)[1]))) as image:
                    left, top, right, bottom = ref["coords"]
                    if not 0 <= left < right <= image.width or not 0 <= top < bottom <= image.height:
                        raise ValueError("Image ROI must lie inside the exact source image")
            elif ref["kind"] == "text":
                text = self.records[ref["record_id"]][ref.get("field", "output.text").split(".")[0]]["text"]
                if not 0 <= ref.get("start", 0) <= ref.get("end", len(text)) <= len(text):
                    raise ValueError("Invalid text range")
            else:
                self.snapshots[ref["snapshot_id"]]["nodes"][ref["node_id"]]
        resolved, parts, ids = super().resolve_refs(refs)
        for item in resolved:
            ref = item["ref"]
            if ref["kind"] == "image":
                meta = copy.deepcopy(self.image_versions[ref["source_image_id"]])
                box, offset = item['crop_box_pixels'], meta['offset']
                root_box = [box[0] + offset[0], box[1] + offset[1], box[2] + offset[0], box[3] + offset[1]]
                self.image_versions[item["image_id"]] = {**meta, 'offset': root_box[:2]}
                identity = {"kind": "image", "source": meta['root_image_id'], "box": root_box, "version": meta["state_version"]}
            else:
                meta = {"state_version": None, "captured_at_epoch": time.time()}
                identity = ref
            evidence_id = "evidence_" + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
            entry = {"id": evidence_id, "kind": ref["kind"], "ref": copy.deepcopy(ref), **meta,
                     "independence_key": hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest(),
                     "semantic_support": "model judgment, not checked by the runtime"}
            if ref["kind"] == "image":
                entry.update(region=root_box, region_coordinate_system='root screenshot pixels', image_id=item["image_id"], sha256=item["sha256"], file=item["file"])
            self.evidence.setdefault(evidence_id, entry)
            item["evidence_id"] = evidence_id
            item["provenance"] = self.evidence[evidence_id]
        append_json(self.directory / "evidence_reads.jsonl", {"snapshot": self.last_snapshot, "resolved": resolved})
        return resolved, parts, ids

    def evidence_current(self, evidence, scopes):
        return evidence.get("unknown_epoch") == self.unknown_epoch and all(
            evidence.get("resources", {}).get(scope, 0) == self.resource_versions.get(scope, 0) for scope in scopes)

    def verify(self, key, claims, *, coverage_review="", uncovered_requirements=(), resolution=None):
        node = self.nodes[key]
        requirements = {r["id"]: r for r in node["requirements"]}
        if len({c["requirement_id"] for c in claims}) != len(claims):
            raise ValueError("Provide one combined coverage assessment per requirement, not duplicate claims")
        if any(c["requirement_id"] not in requirements for c in claims):
            raise ValueError("Unknown requirement_id for the target node")
        if node["error_unresolved"] and not resolution:
            raise ValueError("Uncertain execution needs a resolution note and current evidence; retry recover/verify")
        results, problems = [], []
        for claim in claims:
            requirement = requirements[claim["requirement_id"]]
            issues, covered, independent = [], set(), set()
            if claim["verdict"] != "supported" or claim["coverage"] != "full" or claim["unknowns"]:
                issues.append("claim is incomplete, contradicted or has unknown observations")
            if claim["basis"] != "model_visual":
                issues.append("an inference is not an observed final-state proof")
            for link in claim["evidence"]:
                evidence = self.evidence[link["evidence_id"]]
                if evidence["kind"] != "image":
                    issues.append("task text/graph alone cannot prove the resulting state")
                    continue
                if not self.evidence_current(evidence, requirement["scope"]):
                    issues.append("stale evidence for the required resource versions")
                    continue
                if "region" not in link:
                    raise ValueError("Image evidence links need their actually observed region")
                left, top, right, bottom = link["region"]
                x0, y0, x1, y1 = evidence["region"]
                if not x0 <= left < right <= x1 or not y0 <= top < bottom <= y1:
                    raise ValueError("Claim observation region extends outside the recalled evidence ROI")
                covered.update(link["scope"])
                independent.add(evidence["independence_key"])
            if not set(requirement["scope"]).issubset(set(claim["scope"]) & covered):
                issues.append("evidence does not cover every required object/resource scope")
            if not independent:
                issues.append("no current observed image evidence")
            results.append({**copy.deepcopy(claim), "runtime_issues": list(dict.fromkeys(issues)),
                "unique_observations": len(independent), "semantic_support": "model-judged only"})
            problems.extend(issues)
        missing = set(requirements) - {c["requirement_id"] for c in claims}
        if missing:
            problems.append("unassessed requirements: " + ", ".join(sorted(missing)))
        children = [n for n in self.nodes.values() if n["parent"] == key]
        if any(not n["verified"] or n["status"] != "done" for n in children):
            problems.append("children lack current model-observed verification")
        if any(a["status"] != "resolved" for a in node["ambiguities"]):
            problems.append("unresolved alternative interpretations")
        if not requirements and not children:
            problems.append("no requirements or verified child outcomes")
        if (children or self.VERIFY_ROOT_COVERAGE and key == 'task') and (not coverage_review.strip() or uncovered_requirements):
            problems.append("original-goal coverage review is missing or has uncovered requirements")
        proof = {"kind": "model_visual", "state_version": self.state_version,
            "unknown_epoch": self.unknown_epoch, "resources": copy.deepcopy(self.resource_versions),
            "claims": results, "coverage_review": coverage_review, "uncovered_requirements": list(uncovered_requirements),
            "resolution": resolution, "issues": list(dict.fromkeys(problems)),
            "scope_validity_basis": "model-declared effect boundaries; unknown effects invalidate all",
            "external_verification": False}
        if node.get("verification"):
            node["verification_history"].append(copy.deepcopy(node["verification"]))
        node.update(verification=proof, verified=not problems, status="done" if not problems else "unconfirmed")
        if not problems:
            node["error_unresolved"] = False
        self.invalidate_ancestors_after_verification(key)
        append_json(self.directory / "claim_verifications.jsonl", {"node": key, **proof})
        return proof

    def invalidate_ancestors_after_verification(self, key):
        affected = {self.nodes[key]["parent"]} if self.nodes[key]["parent"] else set()
        affected.update(k for k, n in self.nodes.items() if key in n['depends_on'])
        if affected:
            self.invalidate(affected, "child verification revised")


class TaskMemoryCapability:
    name = "Task_Memory"

    def public_schema(self):
        return {"type": "function", "function": {"name": self.name,
            "description": "Generic original-goal requirements, recursive DAG, exact refs and per-claim evidence. Protocol errors are retryable without recovery children; incomplete evidence stays unconfirmed. All semantic checks are model judgments, never external validation.",
            "parameters": copy.deepcopy(PARAMETERS)}}

    def invoke(self, call, memory):
        args, parts, ids = call.arguments, [], []
        key = args.get("node_id") if isinstance(args, dict) else None
        try:
            Draft7Validator(PARAMETERS).validate(args)
            op = args["op"]
            if op in {"focus", "verify", "recover"} and key is None:
                raise ValueError(f"{op} requires explicit node_id")
            data = {"op": op, "resolved_refs": []}
            if op == "decompose":
                memory.decompose(args["nodes"])
            elif op == "focus":
                node = memory.nodes[key]
                if any(not memory.nodes[d]["verified"] for d in node["depends_on"]):
                    raise ValueError("Dependency lacks current verification; inspect or complete that dependency first")
                memory.focus = key
            elif op == "recall":
                data["resolved_refs"], parts, ids = memory.resolve_refs(args["refs"])
            elif op in {"verify", "recover"}:
                if op == "recover" and not args.get("resolution"):
                    raise ValueError("recover requires resolution and current per-requirement claims; no child is required")
                data["verification"] = memory.verify(key, args["claims"], coverage_review=args.get("coverage_review", ""),
                    uncovered_requirements=args.get("uncovered_requirements", []), resolution=args.get("resolution"))
            elif op == "inspect":
                data["node"] = memory.nodes[key] if key else memory.nodes
            data.update(focus=memory.focus, state_version=memory.state_version, completion_is="model-observed; never independently verified")
            memory.record(self.name, json.dumps(args), json.dumps(data), images=ids, refs=args.get("refs", []), target_node=key)
            data["snapshot_id"] = memory.last_snapshot
            return CapabilityResult(ok=True, data=data,
                payload={"ok": True, "tool_name": self.name, "tool_call_id": call.call_id, "result": data, "error": None},
                evidence=[{"type": "text", "text": json.dumps(data)}, *parts],
                artifact_refs=[ArtifactRef("image", ref) for ref in ids], prepared={"image_refs": ids, "image_parts": parts},
                processor_info={"mode": "custom", "status": "ok"})
        except (KeyError, ValueError, TypeError, ValidationError) as error:
            message = str(error).split("\n", 1)[0] + "; correct arguments or inspect missing evidence, then retry the same operation. No recovery child is needed."
            memory.record(self.name, json.dumps(args), message, ok=False, refs=args.get("refs", []) if isinstance(args, dict) else [],
                target_node=key, error_kind="protocol", retryable=True)
            return failure(call, "retryable_memory_protocol", message,
                details={"target_node": key, "task_facts_unchanged": True, "recovery_child_required": False})


class RecordedCapability:
    def __init__(self, inner):
        self.inner, self.name = inner, inner.name

    def public_schema(self):
        return self.inner.public_schema()

    def invoke(self, call, memory):
        desktop = self.name == "Desktop_Action"
        command = call.arguments.get("command") if isinstance(call.arguments, dict) else None
        if desktop:
            try:
                from examples.osworld import validate_command
                if set(call.arguments) != {"command"}:
                    raise ValueError("Provide exactly one command argument")
                validate_command(command)
                if len(memory.nodes) < 2 or memory.ref_kinds_read != {"text", "mermaid", "image"}:
                    raise ValueError("Decompose and recall original text, a graph node and an image first")
                if command == "DONE":
                    if any(not n["verified"] or n["status"] != "done" or n["error_unresolved"] for n in memory.nodes.values()):
                        raise ValueError("DONE needs current supported requirements and root coverage; unresolved/unknown claims remain unconfirmed")
                elif memory.focus == "task":
                    raise ValueError("Focus an appropriate subtask before changing the desktop")
            except (ValueError, TypeError, SyntaxError) as error:
                memory.record(self.name, json.dumps(call.arguments), str(error), ok=False,
                    error_kind="protocol", retryable=True, target_node=memory.focus)
                return failure(call, "retryable_desktop_protocol", str(error), details={"task_facts_unchanged": True})
        try:
            with memory.desktop_lock:
                result = self.inner.invoke(call, memory)
        except Exception as error:
            if desktop:
                memory.action_changed(uncertain=True)
            memory.record(self.name, json.dumps(call.arguments), str(error), ok=False,
                error_kind="execution_uncertain" if desktop else "observation_tool", target_node=memory.focus)
            raise
        code = (result.error or {}).get("code")
        protocol_failure = not result.ok and code in {"invalid_tool_arguments", "invalid_arguments", "schema_validation_error", "episode_finished"}
        if desktop and not protocol_failure and command != "DONE":
            memory.action_changed(uncertain=not result.ok)
        images = result.prepared.get("image_refs", [])
        if desktop:
            for image in images:
                memory.capture_image(image, "Desktop_Action")
        elif self.name == 'Zoom_In_Tool' and result.ok:
            source = call.arguments.get('image_id')
            if source in memory.image_versions:
                from openvlharness.services.tools.image_utils import coerce_xyxy
                with Image.open(io.BytesIO(base64.b64decode(memory.state.images.registry[source]['data_url'].split(',', 1)[1]))) as image:
                    padding = call.arguments.get('padding', 50)
                    a, b, c, d = call.arguments['coords']
                    box = coerce_xyxy([a-padding, b-padding, c+padding, d+padding], *image.size, 'normalized_xyxy')
                meta = memory.image_versions[source]
                for image_id in images:
                    memory.image_versions[image_id] = {**copy.deepcopy(meta),
                        'offset': [meta['offset'][0] + box[0], meta['offset'][1] + box[1]], 'origin': 'Zoom_In_Tool'}
        memory.record(self.name, json.dumps(call.arguments), json.dumps(compact(result.data or result.error)),
            images=images, ok=result.ok, error_kind="protocol" if protocol_failure else "execution_uncertain" if not result.ok and desktop else None,
            retryable=protocol_failure, target_node=memory.focus)
        return result
