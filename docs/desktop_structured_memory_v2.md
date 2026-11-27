# Goal, claim and evidence memory v2

This is an independent experimental protocol in
`examples.desktop_structured_memory_v2`. The v1 module and completed run remain
available. It adds no application rules, benchmark answers, gold-derived hints,
task-specific actions or success detectors.

## Goals and evidence

Nodes separate a label/action plan from requirements. Each requirement keeps an
exact quote and character-addressable reference to the original user input,
an observable expectation, outcome/preservation kind and object/resource scopes.
Alternative interpretations record distinct final states and a resolution;
unresolved alternatives block completion. Aggregate verification explicitly
reviews original-goal coverage and records uncovered requirements.

`recall` supplies stable evidence IDs, source image/region, capture time, state
version and exact crop provenance. Each verification claim identifies its
requirement, assertion, verdict, observation/inference basis, coverage, unknowns
and evidence links. Image observation regions use the **root screenshot pixel
coordinates** returned in the evidence metadata; they must be contained in the
recalled ROI. Missing, stale, partial or unknown observations remain unconfirmed.
Repeated/nested references to the same source region count as one observation.
Original task text and task graphs cannot themselves prove resulting state.

The runtime checks provenance, geometry, declared scope coverage and versions.
**Semantic relevance, interpretation and object identification remain model
judgments.** A correct reference does not automatically prove the assertion.
These checks cannot eliminate natural-language ambiguity or prevent a model
from falsely describing visible content; no independent visual oracle is added.

## Errors and proof validity

Argument/protocol/precondition failures are retryable transactions attributed
to the requested operation/node. They retain prior task facts, focus and graph;
correcting a malformed call does not require a recovery child. Execution failures
can leave unknown effects, invalidate proofs and require fresh evidence before
recovery. A resolution note plus current claims can recover in place; expanding
subtasks is optional.

Desktop mutations advance resource versions and invalidate affected nodes,
ancestors and dependent work. Goal revisions also invalidate descendants.
Unknown effects (`effects: ["*"]`, the default) invalidate all proofs. Narrower
effects reuse declared requirement scopes and preserve unrelated proofs, but
their boundaries are **model declarations, not independently audited effects**.
Recall/zoom and rejected calls do not change resource state. Historical proofs
are retained; new captures get distinct identities even with identical pixels.
Model checkmarks (`M`) and post-inference whole-task native results (`N`) remain
distinct. No native grader feedback enters inference.

## Evaluation

`python -m examples.desktop_memory_eval_v2 --help` describes the fresh-VM runner.
It verifies a complete v1 hash receipt before and after the run, snapshots all
executed sources and records actual model/prompt parameters. Budget, desktop/zoom
schemas and native evaluator remain the same; v2 changes only the experimental
memory protocol, prompt/schema and proof handling. Its request view omits prior
proof histories, which remain in immutable snapshots. Exact request-view hashes
are saved in `model_view_reads.jsonl` alongside base snapshot receipts.

Run offline regressions with:

```text
python -m pytest tests/test_desktop_structured_memory_v2.py -q
```

The synthetic tests cover incomplete claims, spatial/object coverage,
deduplicated evidence, original-goal provenance, transactional errors, actual
execution uncertainty, stale/shared/independent proofs, identical-pixel capture
versions, graph cycles and the real agent/model-adapter loop without networking.

### Generic source diagnostics and quota recovery

The optional `--memory-version v2.1` retains v2's goal/evidence semantics and
prompt. If a model supplies an exact original quote but guesses incorrect
character offsets, feedback identifies the requirement and matching original
ranges; the model can correct the range or omit optional offsets. Incorrect
explicit ranges still fail transactionally. This only indexes the user's own
text, and adds no task answer, semantic hint or application rule.

`--conservative-quota` controls the runner's single client: 60-second minimum
starts, an initial 120-second cooldown, and a 65-second floor with exponential
429 cooldown capped at 300 seconds (a longer Retry-After still takes precedence).
It retains ten additional attempts and the same inference budget. Actual queue
decisions are logged separately. It neither changes the remote quota nor
controls teammates' traffic, and may still encounter project RPM errors.

### v2.2 readiness and protocol clarification

`--memory-version v2.2` makes readiness depend on declared original-source
outcomes and actual recalled reference kinds. A legitimate leaf root can act;
node count alone does not require an artificial child. Recursive subtasks and
dependency gates remain available. Missing references name the actual missing
kinds. Required fields depend on operation/reference type, protocol errors show
their exact field path, and refs supplied to planning are explicitly reported as
unread until a recall operation resolves them. Mermaid refs name logical keys
in the immutable snapshot's nodes map.

Explicit `effects: []` declares observation-only work. It advances the global
observation version while preserving narrow persistent-resource proofs;
wildcard/global proofs still expire. This is a model-declared assumption, not
an independent mutation detector. Unknown effects retain the conservative
`["*"]` default. Root verification always checks original-goal coverage, including
leaf roots. No benchmark-specific actions, answers or acceptance rules are added.

The prepared prompt and tool policy are saved before inference so an
interrupted trial retains policy provenance. An earlier zero-action trial that
hit the generic root-only guard is preserved separately as a harness
interruption with no native score; it is not a model failure or valid control.
