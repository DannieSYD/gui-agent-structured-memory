# Bounded working context experiment

`examples.desktop_context_eval` compares a fresh full-history arm with a fresh
bounded-context arm on the same original case. Both retain the frozen v4 prompt,
tool schemas, evidence checks, ending policy, native evaluator and 75 model turns.
No auxiliary model, task-specific lesson, file-reading tool or semantic oracle is
introduced. Run this only after the independent v4 evaluation finishes.

The bounded arm sends the original task text, one current memory view, the latest
desktop capture, and at most two complete recent assistant/tool/evidence groups.
The recent groups' recalled/zoom images remain temporary evidence. Older images,
environment inventories and snapshots leave the request but remain in the
lossless source archive and exact-reference memory. Original obligations, all
unknown conditions, immutable target bindings and exact prior failure messages
remain visible. Prior failure history is explicitly distinct from current errors.
The recall surface remains the frozen record text, Mermaid and image references;
archived assistant reasoning is not exposed through a new retrieval tool.

Fixed limits are 24,000 estimated text tokens, 120,000 text bytes, four images and
two recent groups. The estimate uses a pinned public `cl100k_base` table, not the
Kimi tokenizer. Provider-reported tokens are the actual usage evidence. Image
token cost is excluded from the local text estimate. If required content plus the
latest complete group cannot fit, execution fails explicitly; no constraints or
tool arguments are silently truncated. Such failures count against the result.

`context_audit/source_history` preserves exact source messages and image URLs.
`payload_audit/http_payloads.jsonl` records each actual prepared HTTP body hash,
byte count, snapshot markers and duplicate images. Reconstructable manifests
store images once and never store authorization headers. API events retain usage
for invalid 200 responses too. Failed requests without usage remain unknown.

Retry, timeout and pacing match v4: 10 additional retries, 180 seconds per HTTP
request, 60 seconds between starts and server-directed RPM backoff. There is no
task wall deadline. A single sequential A/B on one task cannot establish a
general efficiency or quality improvement; inspect the full token curves,
failures, artifacts and native score together.

Both A/B arms also receive the same transport repair: interrupted chunked bodies
and content-decoding failures retry within the existing 10-additional-retry cap.
The independent v4 run used the earlier classifier and is preserved, including
its prematurely ended response. This common infrastructure repair is separate
from the A/B context variable and is disclosed in the manifest.
