# Pixel-bounded memory assessments (v3)

This independent experimental version removes the v2.2 path that treated a
model-entered evidence `scope` as proof of resource coverage. It has no task,
application, workbook, cell, coordinate or answer rules. Historical versions and
executed source snapshots remain intact.

## What is checked

A recalled image has immutable source-frame identity, capture version, original
pixel extent and crop hash. Evidence links can select smaller contained regions.
Optional pixel targets use exact rectangle-union coverage within the **same
captured frame**. Overlaps, repeated references and matching resource labels
cannot fill an unobserved gap. New real crops can extend that pixel union.

Optional before/after comparisons compute exact RGBA equality without resizing.
They require distinct captured frames, an initial baseline, a current observation
and equal-sized contained regions. The output records changed pixels and both
sources. This is a checkable pixel calculation, not an independent semantic
judge or a resource-equality oracle. Correspondence is proposed by the model.

## What remains unknown

Both first and later resource labels are untrusted. Neither freezing a first
self-report nor accepting a broader label establishes a pixel-to-resource map.
The runtime does not certify arbitrary natural-language claims, object identity,
goal completeness, hidden state, global no-deletion/no-modification claims, or
all unrelated formatting. A local final-state crop alone cannot establish
preservation. Even equal before/after pixels do not establish invisible content
or global preservation. All resource coverage remains explicitly unknown;
model verdicts and checked observation extents are stored separately.

This conservative version deliberately does **not** set semantic `verified`
true during inference. A model may assess requested outcomes, but machine
geometry checks cannot promote those judgments to complete resource proofs.

## Ending without pretending to prove

`finish_review(summary=..., acknowledge_unverified=true)` records every declared
requirement, its model assessment or unassessed status, remaining limitations and
capture version. It permits `DONE` without clearing unknowns or marking goals
verified. An action, goal revision or proof revision makes the finish receipt
obsolete. Dependence metadata is planning metadata, not a semantic proof gate.
Protocol errors preserve facts and do not require recovery children.

This changes the prompt, memory schema, proof semantics, dependency focus and
termination gate. Desktop/zoom tools, model budget and environment observability
are unchanged. Pixel comparisons use existing images; no file reader, state-diff
tool, benchmark reference or inference-time grader is added. Consequently this
is not a pure storage-only comparison. The original native whole-task grader
runs independently after inference and can pass while memory requirements
remain unverified.

## Validation and evaluation

Offline regressions cover scope relabel attacks, first self-reported scopes,
local versus global preservation, overlapping/repeated crops, new-region union,
a raster coverage oracle, actual equal/different pixel pairs, stale observations,
transaction failures, no recursive recovery and a real offline agent loop ending
with retained unknowns. The fresh development-case run preserves v2.2/v1 hashes,
uses original input in a new VM and retains unsuccessful outcomes. Single-case
results cannot establish generalization or memory-only causal improvement.
