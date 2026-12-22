# SortOnce — ContextCon submission plan

Event: ContextCon: Remember Everything (Yugabyte / HackerEarth)
Page: https://www.hackerearth.com/lp/challenges/contextcon
Deadline: **2027-01-17 23:59 PT = 2027-01-18 15:59 Asia/Shanghai**
Prizes: $4,000 / $2,500 / $1,500 / $1,000 best shared memory /
$1,000 people's choice. Judging: Use of Meko 30%, Impact 25%,
Technical execution 20%, Innovation 15%, Presentation 10%.
Theme: 02 Agentic support — "Never Solve It Twice".

## Done (2026-12-22)

- [x] Prototype built and tested locally (14 unit tests passing)
- [x] Demo runs end-to-end on the local fallback backend
- [x] Meko MCP tool names/arguments verified against official docs
- [x] README with architecture, Meko-feature mapping, measured metrics
- [x] Local git repo with initial commit (not pushed anywhere)

## Remaining steps

1. **Register** on HackerEarth for ContextCon (solo, team of 1) and get
   free Meko access. Needs Rahman: account sign-up / login.
2. **Meko Cloud account + API key** (https://cloud.mekodata.ai,
   Settings > API Keys). Needs Rahman: sign-up; key goes in env
   `MEKO_API_KEY` only, never in the repo.
3. **Live run against Meko Cloud**: `MEKO_API_KEY=... python3 run_demo.py`.
   Verify datapack creation, SOP indexing, context_search buckets,
   memory_promote, artifact round-trip, selflearning_status. Fix any
   response-shape surprises in `meko_client.py` extractors. Capture the
   real retrieved-slice numbers and update README metrics if they differ.
   Mind free-tier quotas (1,000 memory searches / context searches,
   10,000 memory adds — plenty for this demo).
4. **Public GitHub repo** (needs Rahman's go-ahead): create
   `yangy637/sortonce`, push, confirm README renders, no secrets in
   history.
5. **Demo video < 5 minutes** (script outline below). Record terminal +
   Meko portal side by side so judges see the datapack fill up.
6. **Submit on HackerEarth** before the deadline: video link, public repo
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
- 4:00–4:40 Metrics: 41,127 chars of raw history vs 1,999-char retrieved
  slice (20.6×), token tracking, self-learning status.
- 4:40–5:00 Close: only verified fixes get shared; governance is why
  agents can trust the memory. Theme fit line.

## Risks / open questions

- Meko response shapes for search buckets are parsed defensively but not
  yet exercised against the live cloud (no API key yet) — step 3 settles it.
- Knowledge-base indexing is async; the client polls
  `knowledgebase_document_status`, but first search may still lag.
- People's Choice ($1,000) needs community votes; not counted on.
