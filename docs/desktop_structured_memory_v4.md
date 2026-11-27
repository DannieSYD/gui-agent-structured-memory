# Graded evidence sufficiency (v4)

v4 replaces blanket unknowns with useful positive and negative checks. The
protocol contains no application, task, document-format, coordinate or answer
rules. It reads existing image observations, not files, graders or references.

| Level | A passing check establishes | Remaining trust boundary |
| --- | --- | --- |
| M | A model visual judgment with real source/version, complete fixed-view pixel coverage and checked context tracking | Object identity, semantic support, initial target interpretation and goal completeness are model judgments. |
| P | Equal RGB values over explicit fixed baseline/current view bounds | Pixel equality does not establish hidden data, resource-wide preservation, alpha/metadata equality or semantic correspondence. |
| N | The independent native whole-task score after inference | Never available as an inference tool or feedback signal. |

## Propositions and extent

Original quoted requirements, expectations, modes, scopes and view slots cannot
be removed or rewritten later. New requirements can be appended as refinements.
Every declared slot must be covered. Claims check the stored proposition rather
than replacing it with an easier assertion. Default outcomes use visual checks;
default preservation is resource-global and cannot pass from local screenshots.
An explicitly bounded pixel-preservation proposition may use P. Pixel equality
cannot substitute for an arbitrary outcome predicate.

A view binding records real frame pixels, a fixed target rectangle and one or
more outside context patches. Exact unique patch matching must establish a
consistent translation into a later captured frame. Scope strings never supply
coverage; actual same-frame rectangle unions do. Repeated or overlapping crops
cannot fill unseen gaps. Existing bindings cannot be shrunk or relabelled.

The binding is **not** a trusted first self-report of resource extent. Its pixel
source and correspondence are checked; why that rectangle denotes the intended
object and adequately expresses the original goal remains a visible M-level
assumption. v4 cannot independently prove a natural-language interpretation or
resist every adversarial initial target selection. It does not advertise those
model judgments as program-certified semantic completeness.

## Changes, unknowns and ending

Relevant effect/version changes invalidate affected claims, ancestors and
planning dependents. Unrelated declared scopes can persist conditionally; model
effect declarations are not audited mutation footprints. New captures also check
actual tracked target pixels: a visible change overrides a claimed readonly
action. Unchanged bounded appearance can transfer an existing M assessment to a
new capture, or recheck P, through a saved pixel derivation. Missing/ambiguous
context supplies no derivation. Unknown execution needs explicit recovery.

Insufficient evidence remains unconfirmed with actionable missing-area/context
feedback. Protocol mistakes preserve facts and require no recursive recovery.
A finish review can acknowledge unknowns and end the rollout, while those tasks
remain unverified. The user-visible conclusion always includes remaining
requirements and unresolved goal/dependency reviews; the raw model answer is
retained separately. Native grading never overwrites M/P state.

## Comparison limits

This changes prompts, schemas, bounded proof computation, invalidation, ending
and final-result rendering. Desktop/zoom execution and environment observability
are unchanged. Target tracking and RGB comparisons compute on already available
captures; no document/state reader or external semantic judge is added. This is
not a pure memory-storage causal ablation. A single development-case result,
including an unsuccessful one, cannot establish generalization.
