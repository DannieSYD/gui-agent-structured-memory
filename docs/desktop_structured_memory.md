# Experimental structured desktop memory

`examples.desktop_structured_memory` adds a per-episode task graph to the existing
image registry. The repository's original `MemoryStore` has image, binding and
URL inventories; it does not implement recursive tasks or Mermaid state.

The experiment adds `Task_Memory` alongside the unchanged `Desktop_Action` and
`Zoom_In_Tool` schemas. The model decomposes tasks recursively, declares
dependencies, focuses ready work, recalls references, verifies observations and
expands recovery children. Parallel dependencies are representable; a single
agent and lock serialize all shared-desktop operations. No subagents are launched.

Each recorded tool step has input/output `text`, `images`, `mermaid` and `refs`.
The `mermaid` field points to an immutable snapshot rather than duplicating graph
bytes. Current snapshots and recent records enter the next model request through
the native environment-update mechanism. Older conversation history is retained,
matching the control's history policy. No prior task answers or generic lesson
library are seeded into the graph.

References support:

- Text: record ID, `input.text`/`output.text`, and character `start`/`end`.
- Mermaid: immutable snapshot ID and exact node ID.
- Image: exact `source_image_id`, integer screenshot-pixel coordinates
  `[left, top, right, bottom]`, and pixel padding. Crops retain source provenance
  and hashes. Unknown IDs fail instead of using the image registry's permissive
  single-image fallback. These coordinates differ from the existing zoom tool's
  normalized coordinates.

Completion requires recalled post-action image evidence, a concrete model
verification, verified children and no unresolved error. Only verified completion
renders ✅. This is **model visual verification**, not an independent subtask
oracle. Native grading happens after inference and reconciles the root state.
Capability errors enter the graph; native parser/protocol errors remain in the
trajectory, and terminal inference errors are recorded at the root.

## Run and compare

`examples.desktop_memory_eval` runs Calc T8 from original inputs in a new VM,
then optionally starts a new control VM. Both use Kimi K3, strict 75 logical
model requests, 4096 output tokens, 180-second HTTP timeout, ten additional
retries, a 20-second request-start interval and Retry-After. There is no task
deadline or separate desktop-step cap. Memory operations consume the same
75-request budget. The memory arm additionally changes the prompt, exposes
`Task_Memory` and enforces memory/verification preconditions; this is not a
memory-storage-only ablation.

With `FLASHFLAME_API_KEY` supplied in the environment:

```text
python -m examples.desktop_memory_eval --prepared <prepared-dataset> \
  --osworld-repo <OSWorld> --vm <Ubuntu.qcow2> --output-dir <new-run> \
  --with-control --wait-run <existing-batch>
```

The wait gate creates no VM or API traffic. Inputs, source, task configuration
and actual API parameters are recorded. Native Calc T8 metrics/options remain
unchanged. Post-inference diagnostics separate row hiding, background styles,
cell-value preservation and other formatting differences; serialization-only
format differences should not automatically be called unintended edits.

Evidence includes `memory/records.jsonl`, immutable JSON/Mermaid snapshots,
`memory/model_input_reads.jsonl`, `memory/reference_reads.jsonl`, crop PNGs,
the native trajectory and saved workbook. Request receipts prove snapshots
were supplied to subsequent decisions; explicit reference operations prove
retrieval, without claiming to measure the model's internal attention.
