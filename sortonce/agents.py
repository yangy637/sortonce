"""SortOnce agents: Inspector, Diagnostician, Handover.

The agents are deterministic rule engines on purpose: the hackathon entry is
about the shared context layer (Meko), not about a novel LLM. Any LLM can be
dropped into the Diagnostician later; what must not change is the contract --
search shared memory before diagnosing, write the decision trace, store the
verified fix, promote it for the next shift.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

INSPECTOR = "sortonce-inspector"
DIAGNOSTICIAN = "sortonce-diagnostician"
HANDOVER = "sortonce-handover"

CLASSES = ("damaged_barcode", "bad_posture", "dirty_scanner_head",
           "unrecognized")


def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token). Labelled as an estimate
    everywhere it is reported; character counts are the measured quantity."""
    return math.ceil(len(text) / 4)


def classify(incident) -> tuple:
    """Return (failure_class, confidence, evidence list)."""
    s = incident.signals
    drop = s.get("read_rate_before", 0) - s.get("read_rate_now", 0)
    evidence = []
    if s.get("label_condition") in ("torn_and_wet", "smudged", "missing"):
        evidence.append(f"label condition: {s['label_condition']}")
        evidence.append(f"scanner read rate steady (drop {drop:.1f} pts)")
        return "damaged_barcode", 0.92, evidence
    if s.get("posture") in ("tilted", "overlapping", "label_down"):
        evidence.append(f"posture: {s['posture']}")
        return "bad_posture", 0.88, evidence
    if drop >= 10 and s.get("neighbour_scanners_healthy"):
        evidence.append(
            f"read rate fell {s['read_rate_before']}% -> "
            f"{s['read_rate_now']}% on {incident.scanner} only")
        evidence.append("neighbouring scanners healthy, labels intact")
        evidence.append(
            f"degraded for {s.get('minutes_degraded', '?')} minutes")
        return "dirty_scanner_head", 0.85, evidence
    evidence.append("no equipment signature, no label/posture cause")
    return "unrecognized", 0.5, evidence


@dataclass
class Diagnosis:
    incident_id: str
    failure_class: str
    confidence: float
    path: str                      # "recall" | "sop_guided" | "from_scratch"
    action: str
    decision_trace: str
    recalled: list = field(default_factory=list)   # memory/kb hits used
    retrieved_chars: int = 0
    steps: int = 0                 # diagnostic steps taken (simulated work)


class InspectorAgent:
    """Ingests patrol notes + scan logs, classifies, writes to Meko."""

    def __init__(self, backend, conversation_id):
        self.backend = backend
        self.conversation_id = conversation_id

    def inspect(self, incident) -> tuple:
        failure_class, confidence, evidence = classify(incident)
        summary = (
            f"Incident {incident.incident_id} on scanner {incident.scanner} "
            f"chute {incident.chute} ({incident.shift}): classified as "
            f"{failure_class} (confidence {confidence:.2f}). "
            f"Operator note: {incident.operator_note} "
            f"Evidence: {'; '.join(evidence)}."
        )
        memory_id = self.backend.memory_add(
            summary, agent_id=INSPECTOR,
            metadata={"incident_id": incident.incident_id,
                      "failure_class": failure_class,
                      "scanner": incident.scanner})
        self.backend.conversation_add_message(
            self.conversation_id,
            input_text=(f"[patrol] {incident.operator_note}\n"
                        + "\n".join(incident.log_excerpt)),
            output_text=summary,
            agent_id=INSPECTOR,
            reasoning="; ".join(evidence),
            plan=[f"classify as {failure_class}",
                  "hand to diagnostician with shared-memory search first"])
        return failure_class, confidence, evidence, memory_id


# From-scratch checklists: what a technician/agent does with no memory.
SCRATCH_PLAYBOOK = {
    "dirty_scanner_head": (
        ["rule out label damage across failing parcels",
         "rule out posture/induction change",
         "compare neighbour scanner read rates",
         "inspect scanner window for dust film / tape residue",
         "clean window with lint-free wipe",
         "recalibrate scanner and watch read rate for 5 minutes"],
        "Clean the scanner window with a lint-free wipe, recalibrate, "
        "and verify read rate recovery before returning to service."),
    "damaged_barcode": (
        ["confirm label damage on the failing parcel",
         "check scanner health on other parcels"],
        "Route the parcel to manual keying; keep the line running."),
    "bad_posture": (
        ["check induction posture and label orientation"],
        "Re-induct the parcel label-up, separated from neighbours."),
    "unrecognized": (
        ["capture the unknown code format",
         "check routing table version"],
        "Hold the parcel and escalate for a routing-table update."),
}


class DiagnosticianAgent:
    """Searches shared Meko context BEFORE diagnosing. That order is the
    whole product: memory first, checklist only when memory is empty."""

    def __init__(self, backend, conversation_id):
        self.backend = backend
        self.conversation_id = conversation_id

    def diagnose(self, incident, failure_class, confidence) -> Diagnosis:
        query = (
            f"{failure_class.replace('_', ' ')} scanner {incident.scanner} "
            f"read rate drop verified fix {incident.operator_note}")
        buckets = self.backend.context_search(
            query, agent_id=DIAGNOSTICIAN, limit=10)
        memory_hits = buckets.get("memory", [])
        kb_hits = buckets.get("knowledge_base", [])

        def verified_in(hits):
            return [h for h in hits
                    if "VERIFIED FIX" in h["text"]
                    and failure_class.replace("_", " ")
                    in h["text"].lower()]

        verified = verified_in(memory_hits + kb_hits)
        if not verified:
            # Incident summaries can outrank the fix memory in a broad
            # search (live-verified); ask memory directly for the fix.
            targeted = self.backend.memory_search(
                f"VERIFIED FIX {failure_class.replace('_', ' ')} "
                f"scanner {incident.scanner}",
                agent_id=DIAGNOSTICIAN, limit=10)
            seen = {h.get("id") for h in memory_hits}
            memory_hits += [h for h in targeted if h.get("id") not in seen]
            verified = verified_in(memory_hits)
        retrieved = memory_hits + kb_hits
        retrieved_chars = sum(len(h["text"]) for h in retrieved)
        if verified:
            best = verified[0]
            trace = (
                f"Recalled verified fix from shared memory "
                f"(hit id={best.get('id') or 'n/a'}, "
                f"score={best.get('score')}). Prior incident solved this "
                f"exact signature on {incident.scanner}; re-diagnosis "
                f"skipped. Relied on: \"{best['text'][:160]}...\"")
            diag = Diagnosis(
                incident.incident_id, failure_class, 0.95, "recall",
                action=best["text"], decision_trace=trace,
                recalled=verified, retrieved_chars=retrieved_chars, steps=2)
        elif kb_hits:
            steps, action = SCRATCH_PLAYBOOK[failure_class]
            trace = (
                f"No verified fix in shared memory yet. SOP knowledge "
                f"matched ({len(kb_hits)} chunk(s)); following the "
                f"from-scratch checklist ({len(steps)} steps) and will "
                f"store the outcome so the next shift recalls instead.")
            diag = Diagnosis(
                incident.incident_id, failure_class, confidence,
                "sop_guided", action=action, decision_trace=trace,
                recalled=kb_hits, retrieved_chars=retrieved_chars,
                steps=len(steps))
        else:
            steps, action = SCRATCH_PLAYBOOK[failure_class]
            trace = (
                f"No verified fix or SOP chunk matched this signature "
                f"({len(memory_hits)} memory hit(s) checked). Running "
                f"the {len(steps)}-step from-scratch checklist; outcome "
                f"will be stored so the next shift recalls instead.")
            diag = Diagnosis(
                incident.incident_id, failure_class, confidence,
                "from_scratch", action=action, decision_trace=trace,
                recalled=[], retrieved_chars=retrieved_chars,
                steps=len(steps))

        self.backend.conversation_add_message(
            self.conversation_id,
            input_text=(f"[diagnose] {incident.incident_id} "
                        f"class={failure_class} query=\"{query}\""),
            output_text=f"[{diag.path}] {diag.action}",
            agent_id=DIAGNOSTICIAN,
            reasoning=diag.decision_trace,
            plan=[f"path={diag.path}",
                  f"diagnostic steps={diag.steps}",
                  "store verified outcome to shared memory"])
        self.backend.track_token_usage(
            self.conversation_id,
            name=f"diagnose-{incident.incident_id}",
            input_tokens=estimate_tokens(query) + estimate_tokens(
                "".join(h["text"] for h in retrieved)),
            output_tokens=estimate_tokens(diag.action + diag.decision_trace))
        return diag

    def record_verified_fix(self, incident, failure_class, fix_text) -> str:
        memory_id = self.backend.memory_add(
            fix_text, agent_id=DIAGNOSTICIAN,
            metadata={"incident_id": incident.incident_id,
                      "failure_class": failure_class,
                      "scanner": incident.scanner, "verified": True})
        self.backend.conversation_add_message(
            self.conversation_id,
            input_text=f"[verify] {incident.incident_id} fix applied",
            output_text=fix_text,
            agent_id=DIAGNOSTICIAN,
            reasoning="Fix confirmed working on the line; storing as a "
                      "verified memory for future recall.",
            plan=["promote to shared knowledge at handover"])
        return memory_id


class HandoverAgent:
    """Builds the shift-handover artifact from shared context and promotes
    verified fixes from private memory into shared knowledge."""

    def __init__(self, backend, conversation_id):
        self.backend = backend
        self.conversation_id = conversation_id

    def generate_report(self, diagnoses, fix_memory_ids) -> tuple:
        promoted = []
        if fix_memory_ids:
            promoted = self.backend.memory_promote(
                fix_memory_ids, agent_id=HANDOVER)
        lines = [
            "# Shift handover report (SortOnce, synthetic demo data)",
            "",
            "## Incidents this period",
        ]
        for d in diagnoses:
            lines.append(
                f"- {d.incident_id}: {d.failure_class} via {d.path} "
                f"({d.steps} diagnostic steps). Action: {d.action[:200]}")
        lines += [
            "",
            "## Knowledge promoted to shared memory",
            f"- {len(promoted)} verified fix(es) promoted; every agent and "
            "shift on this datapack can now recall them.",
            "",
            "## Watch list",
            "- Scanner S3 window: dust film recurs roughly every 2 days; "
            "add to patrol checklist.",
        ]
        report = "\n".join(lines) + "\n"
        digest = self.backend.artifact_put(
            "handover-report.md", report.encode("utf-8"),
            "text/markdown", agent_id=HANDOVER)
        self.backend.conversation_add_message(
            self.conversation_id,
            input_text="[handover] end of period",
            output_text=f"Handover artifact stored, sha256={digest}",
            agent_id=HANDOVER,
            reasoning="Report generated from shared context only; "
                      "verified fixes promoted before writing.",
            plan=["next shift starts from shared memory, not from zero"])
        return report, digest, promoted
