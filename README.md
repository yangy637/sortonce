# SortOnce — never solve the same sorting fault twice

**ContextCon: Remember Everything** entry (Theme 02, Agentic support:
"Never Solve It Twice").

Parcel-sorting centers run on shifts. The night shift spends 40 minutes
figuring out why scanner S3 suddenly misses a quarter of its parcels; two
days later the day shift hits the same fault and starts from zero — the
knowledge walked out the door with the previous crew. SortOnce gives three
cooperating agents **one shared Meko datapack**, so the second occurrence
of any fault is resolved by recall, with a decision trace proving which
prior incident the fix came from.

> All data in this repo is synthetic, modelled on generic sorting
> operations. No real operator data is used or claimed.

## The three agents

| Agent | Job | Meko writes |
|---|---|---|
| **Inspector** | Ingests patrol notes + scan-failure logs, classifies the failure (`damaged_barcode`, `bad_posture`, `dirty_scanner_head`, `unrecognized`) with evidence | `memory_add` (incident), `conversation_add_message` (raw note + log excerpt + reasoning) |
| **Diagnostician** | **Searches shared memory before diagnosing.** Verified fix found → recall path. Otherwise SOP-guided checklist, then stores the verified outcome | `context_search`, `conversation_add_message` with `reasoning` + `plan` (the decision trace), `memory_add` (verified fix), `track_token_usage` |
| **Handover** | Promotes verified fixes from private memory to shared knowledge; generates the shift-handover report from shared context | `memory_promote`, `artifact_put` / `artifact_get` (report, content-addressed) |

```mermaid
flowchart LR
    subgraph datapack["One Meko datapack (YugabyteDB)"]
        MEM[Private memory]
        KB[Knowledge base<br/>SOP + promoted fixes]
        CONV[Conversations<br/>+ decision traces]
        ART[Artifacts<br/>handover reports]
    end
    INS[Inspector] -->|memory_add<br/>conversation_add_message| MEM
    INS --> CONV
    DIA[Diagnostician] -->|context_search FIRST| MEM
    DIA -->|context_search| KB
    DIA -->|reasoning + plan| CONV
    DIA -->|verified fix| MEM
    HAN[Handover] -->|memory_promote| KB
    HAN -->|artifact_put| ART
```

## How Meko is used (mapped to the 30% "Use of Meko" criterion)

- **Memory** — `memory_add` stores every classified incident and every
  verified fix; `memory_search` / `context_search` recall them across
  agents and shifts. The Diagnostician is *forbidden* from diagnosing
  before searching.
- **Conversations** — each agent writes to its own stored conversation
  (`conversation_create` with a dedup `session_id`; Meko enforces
  conversation ownership per agent, live-verified), all in the same
  datapack; every turn is saved with `conversation_add_message`,
  including raw operator notes and log excerpts, with deterministic
  seeds so re-runs do not duplicate turns.
- **Decision tracing** — each diagnosis turn carries `reasoning` (which
  prior incident was relied on, hit id and score, or why memory was empty)
  and `plan`. "Why did the agent do that?" is answerable in one lookup.
- **Knowledge** — the equipment SOP is uploaded with
  `knowledgebase_upload_document` (presigned-URL flow) and searched via
  the knowledge bucket of `context_search`; verified fixes join it through
  promotion.
- **Learning / sharing** — `memory_promote` moves verified fixes from
  private memory into the datapack's shared knowledge layer at handover,
  so every agent and every shift inherits them. Unverified observations
  stay private until a fix is confirmed on the line.
- **Artifacts** — the handover report is stored with `artifact_put`
  (SHA-256 content-addressed, idempotent) and read back with
  `artifact_get` to prove round-trip integrity.
- **Postgres inside the context** — the datapack itself is the governed
  store: memory, knowledge, conversations, traces and artifacts live in
  one YugabyteDB-backed datapack selected by `datapack_id` on every tool
  call, instead of five disconnected stores the agents must reconcile.
- **Observability** — `track_token_usage` attributes context spend per
  diagnosis; `selflearning_status` is queried at the end of the demo to
  surface weak searches (Meko Cloud only).
- **Datapack provisioning** — `datapack_search` / `datapack_create` make
  setup one command; no manual portal steps.

Tool names and argument names were verified against the official Meko MCP
reference (https://docs.mekodata.ai/reference/mcp-server/) on 2026-12-22.
There is no general-purpose Python SDK for Meko, so `sortonce/meko_client.py`
is a small stdlib-only MCP (streamable HTTP, JSON-RPC 2.0) client.

## Measured demo results

Live against Meko Cloud on 2026-12-22 (free tier, `sortonce` datapack,
synthetic seed data; character counts measured, token counts are a
~4 chars/token estimate):

- SOP upload + indexing completed in **63 s** on first upload
  (`knowledgebase_upload_document` presigned flow, polled to
  `completed`); re-runs return `already_uploaded` in under a second.
- Incident 1 (dirty scanner head, day 1): SOP-guided checklist,
  **6 diagnostic steps**, verified fix stored as memory.
- Incident 2 (same fault, day 3, different shift): **recall path,
  2 diagnostic steps**; decision trace cites the INC-2026-1201 verified
  fix (hit score 0.70). Full live run: 27.5 s wall clock.
- Incident 3 (torn/wet barcode): classified `damaged_barcode`, routed to
  manual keying per SOP; line kept running.
- Handover: 3 verified fixes promoted to shared knowledge; report
  artifact (929 chars) stored and read back identical.
- `selflearning_status` after the run: search quality 89%
  (8 of 9 searches rated high).

Context-size comparison, measured on the live run:

| Approach | Context fed to the agent |
|---|---|
| Naive "stuff all history" (720 raw shift log lines) | 41,127 chars (~10,282 tokens est.) |
| Retrieved slice for incident 2 (memory + SOP hits) | 4,147 chars (~1,037 tokens est.) |

That is a **9.9× smaller** context for the recall diagnosis — and the
retrieved slice contains the *proven fix*, not 720 lines of noise.
(The offline fallback backend reproduces the same story with keyword
retrieval: 1,999-char slice, 20.6×, because it returns fewer hits.)

## Run it

Requires Python 3.10+. No third-party packages.

```sh
# 1. No key: full demo on the clearly-labelled in-memory fallback
python3 run_demo.py

# 2. Meko Cloud (free account at https://cloud.mekodata.ai,
#    key from Settings > API Keys; keys start with mko_tkn_)
export MEKO_API_KEY="mko_tkn_..."
python3 run_demo.py
# optional: pin an existing datapack instead of find-or-create "sortonce"
export MEKO_DATAPACK_ID="..."

# Tests (fallback backend, no key needed)
python3 -m unittest discover -s tests -v
```

The fallback backend (`sortonce/local_backend.py`) implements the same
interface with simple keyword-overlap retrieval so judges can run
everything offline. It is labelled as NOT Meko in every run; with a key,
the identical agent code talks to `https://mcp.mekodata.ai/mcp`
(Bearer auth + User-Agent, per Meko Cloud requirements) and gets hybrid
semantic/keyword/entity ranking, governed sharing and decision traces.

## Layout

```
sortonce/
  agents.py        Inspector / Diagnostician / Handover + classification
  meko_client.py   Meko Cloud MCP client (stdlib only)
  local_backend.py in-memory fallback, same interface
  seed_data.py     synthetic incidents, SOP, raw shift logs
  demo.py          end-to-end story + measured metrics
tests/             18 unittest cases (classification, recall, handover)
docs/submission-plan.md
```

## Design notes

- The agents are deterministic rule engines on purpose: the entry is about
  the shared context layer. An LLM can be dropped into the Diagnostician
  without changing the contract — *search first, trace the decision, store
  the verified fix, promote at handover*.
- Only **verified** fixes are promoted to shared knowledge. A wrong guess
  shared to every shift is worse than no memory; governance is the point.
