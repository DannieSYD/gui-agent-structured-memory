"""Bounded event-derived view, including the prior expectation and actual result."""
import base64
import copy
import io

from PIL import Image

from examples.desktop_working_context import WorkingContext, digest, image_parts


def capture_zoom(memory, arguments, images):
    """Keep the existing zoom crop's real source geometry, not a new root frame."""
    from openvlharness.services.tools.image_utils import coerce_xyxy
    source = arguments["image_id"]
    meta = memory.image_versions[source]
    data = memory.state.images.registry[source]["data_url"]
    with Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))) as image:
        a, b, c, d = arguments["coords"]
        padding = arguments.get("padding", 50)
        box = coerce_xyxy([a-padding, b-padding, c+padding, d+padding], *image.size, "normalized_xyxy")
    for image in images:
        memory.image_versions[image] = {**copy.deepcopy(meta), "origin": "Zoom_In_Tool",
                                       "offset": [meta["offset"][0] + box[0], meta["offset"][1] + box[1]]}


def graph_view(memory):
    ancestors, key = [], memory.focus
    while key:
        ancestors.append(key)
        key = memory.nodes[key]["parent"]
    selected = set(ancestors)
    selected.update(k for k, n in memory.nodes.items() if n["kind"] == "repair" and not n["verified"])
    selected.update(k for k, n in memory.nodes.items() if n["pending_io"])
    while True:
        expanded = selected | {d for k in selected for d in memory.nodes[k]["depends_on"]}
        expanded.update(memory.nodes[k]["parent"] for k in selected if memory.nodes[k]["parent"])
        if expanded == selected:
            break
        selected = expanded
    active = {}
    pending = []
    for key, node in memory.nodes.items():
        if key not in selected:
            continue
        item = {"id": key, "parent": node["parent"], "goal": node["label"],
                "work_state": node["work_state"], "verified": node["verified"],
                "requirements": copy.deepcopy(node["requirements"]),
                "claims": copy.deepcopy(node.get("verification", {}).get("claims", [])),
                "finding": copy.deepcopy(node["observed_failure"]),
                "remaining_obligations": memory.remaining_obligations(key),
                "evidence_recovery": copy.deepcopy(node["evidence_recovery"]),
                "evidence_refs": list(node["evidence_refs"]),
                "attempts": [{k: memory.records[r].get(k) for k in
                              ("id", "tool", "ok", "expect", "write_scope", "state_version", "error_kind")}
                             for r in node.get("attempts", [])]}
        if node["pending_io"]:
            record = memory.records[node["pending_io"]]
            pending.append(record["id"])
            item["previous_expect_and_result"] = {
                "expect": record["expect"], "record_id": record["id"],
                "operation_ok": record["ok"], "actual_result": record["output"],
                "instruction": "Compare with the supplied pixels. Submit a finding only if unexpected; continuing does not verify a claim."}
        active[key] = item
    limit = memory.maximum_primary_requests
    return {"id": memory.last_snapshot, "protocol": memory.PROTOCOL_VERSION,
            "state_authority": "events.jsonl", "checkpoint_is_disposable": True,
            "focus": memory.focus, "ancestor_chain": list(reversed(ancestors)),
            "original_requirements": {k: copy.deepcopy(v) for k, v in memory.original_obligations.items() if k.startswith("task/")},
            "active_nodes": active,
            "goal_frontier": [{"id": k, "parent": n["parent"], "goal": n["label"],
                               "verified": n["verified"], "work_state": n["work_state"]}
                              for k, n in memory.nodes.items()],
            "execution_frontier": memory.ready_frontier(),
            "unverified_requirements": memory.final_state()["unverified_requirements"],
            "target_contracts": {k: copy.deepcopy(v) for k, v in memory.bindings.items() if v["node_id"] in selected},
            "pending_result_records": pending, "interrupted_action": memory.pending_action,
            "budget": {"maximum_primary_requests": limit, "current_request": memory.last_model_request,
                       "requests_remaining_after_this": max(0, limit-memory.last_model_request) if limit is not None else None}}


class GraphWorkingContext(WorkingContext):
    def __init__(self, store, directory, **kwargs):
        super().__init__(store, directory, mode="bounded", **kwargs)

    def environment_note(self):
        return "Explicit beliefs and unresolved findings persist. No finding submitted is not a verified claim."

    def view(self):
        return graph_view(self.store)

    def compile(self, payload, request_number):
        compiled, receipt = super().compile(payload, request_number)
        supplied = {digest(url.encode()) for _, _, url in image_parts(compiled["messages"])}
        seen = [key for key, entry in self.store.state.images.registry.items()
                if digest(entry["data_url"].encode()) in supplied]
        pending = [n["pending_io"] for n in self.store.nodes.values() if n["pending_io"]]
        self.store.mark_input(request_number, seen, pending, receipt)
        return compiled, receipt
