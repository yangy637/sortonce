# SortOnce — ContextCon submission plan

Event: ContextCon: Remember Everything (Yugabyte / HackerEarth)
Page: https://www.hackerearth.com/lp/challenges/contextcon
Deadline: **2027-01-17 23:59 PT = 2027-01-18 15:59 Asia/Shanghai**
Prizes: $4,000 / $2,500 / $1,500 / $1,000 best shared memory /
$1,000 people's choice. Judging: Use of Meko 30%, Impact 25%,
Technical execution 20%, Innovation 15%, Presentation 10%.
Theme: 02 Agentic support — "Never Solve It Twice".

## Done (2026-12-22)

- [x] Prototype built and tested locally (18 unit tests passing)
- [x] Demo runs end-to-end on the local fallback backend
- [x] Meko MCP tool names/arguments verified against official docs
- [x] README with architecture, Meko-feature mapping, measured metrics
- [x] Registered on HackerEarth (solo), email verified
- [x] Meko Cloud free account + API key (key in Secure Vault / env only,
      never in the repo); `sortonce` datapack created in the portal
- [x] Public GitHub repo: https://github.com/yangy637/sortonce
- [x] **Live run against Meko Cloud verified** (2026-12-22): SOP upload
      + indexing 63 s first time; incident 1 SOP-guided 6 steps;
      incident 2 recall path 2 steps citing INC-2026-1201 fix
      (score 0.70); incident 3 SOP-guided; 3 fixes promoted; handover
      artifact read back identical; retrieved slice 4,147 chars vs
      41,127 raw (9.9x, tokens estimated); self-learning quality 89%.
      Response-shape fixes from the live run are in `meko_client.py`
      (conversation_id required on nearly every tool, per-agent
      conversation ownership, `chunk_text`/`data` body fields,
      error-payload detection, metadata as JSON string).

## Remaining steps

1. **Demo video < 5 minutes** (script outline below). Record terminal +
   Meko portal side by side so judges see the datapack fill up. Note:
   the live datapack already contains demo memories from verification
   runs, so incident 1 may recall instead of starting empty on camera;
   either narrate that honestly or record the offline fallback for the
   day-1 beat and the live portal for recall/promotion.
2. **Submit on HackerEarth** before the deadline: video link, public repo
   link, docs (README + this plan's metrics). Submit at least a day early;
   do not ride the 2027-01-18 15:59 Shanghai deadline.

## Video script outline (<5 min)

- 0:00–0:30 Problem: shifts rotate, fault knowledge walks out the door.
  Same scanner fault diagnosed twice, days apart.
- 0:30–1:00 Architecture: three agents, one Meko datapack (diagram).
- 1:00–2:00 Incident 1 live: Inspector classifies, Diagnostician searches
  memory (empty), SOP-guided checklist, verified fix stored. Show the
  memory + conversation trace appearing in the Meko portal.
- 2:00–3:15 Incident 2, "two days later": recall path, decision trace
  citing INC-2026-1201, 6 steps → 2 steps. This is the money shot.
- 3:15–4:00 Handover: promotion to shared knowledge, artifact report,
  read-back. Incident 3 quick cut (different class, SOP routing).
- 4:00–4:40 Metrics: 41,127 chars of raw history vs 4,147-char live
  retrieved slice (9.9×), token tracking, self-learning status (89%).
- 4:40–5:00 Close: only verified fixes get shared; governance is why
  agents can trust the memory. Theme fit line.

## Risks / open questions

- Knowledge-base indexing is async (63 s for the SOP on first upload);
  the client polls `knowledgebase_document_status` to completion.
- `datapack_create` via MCP returned INTERNAL_ERROR on 2026-12-22 with
  two datapacks already on the free account (possible free-tier cap);
  the demo's find-or-create path is verified for existing datapacks,
  creation is verified only via the portal.
- Re-running the demo adds duplicate incident/fix memories (memory_add
  does not dedup identical text); conversation turns dedup by seed.
- People's Choice ($1,000) needs community votes; not counted on.
