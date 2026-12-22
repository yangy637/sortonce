"""SortOnce end-to-end demo.

Run:  python3 -m sortonce.demo            (local fallback, no key needed)
      MEKO_API_KEY=mko_tkn_... python3 -m sortonce.demo   (Meko Cloud)

Story: incident 1 is diagnosed from scratch and its verified fix is stored;
incident 2 (same fault, later shift) is resolved by recalling shared
memory with a decision trace; incident 3 is a different class handled from
the SOP in the knowledge base; the handover agent promotes verified fixes
to shared knowledge and stores the report as an artifact.
"""
from __future__ import annotations

import time

from . import seed_data
from .agents import (DiagnosticianAgent, HandoverAgent, InspectorAgent,
                     estimate_tokens)
from .meko_client import backend_from_env


def run_demo(backend=None, verbose=True, datapack_name="sortonce") -> dict:
    backend = backend or backend_from_env()
    log = print if verbose else (lambda *a, **k: None)

    log("=" * 72)
    log("SortOnce -- never solve the same sorting fault twice")
    log(f"Backend: {backend.name}")
    if "local" in backend.name:
        log("NOTE: no MEKO_API_KEY set, so this run uses the in-memory "
            "fallback.\n      Set MEKO_API_KEY to run the identical flow "
            "against Meko Cloud.")
    log("=" * 72)

    run_started = time.monotonic()
    datapack_id = backend.ensure_datapack(datapack_name)
    log(f"\n[setup] datapack: {datapack_id}")
    # Conversation first: Meko tools require conversation_id for trace
    # nesting (live-verified), including the knowledge-base upload.
    conversation_id = backend.conversation_create(
        agent_id="sortonce-inspector",
        session_id="sortonce-demo-session",
        title="SortOnce incident handling (synthetic demo)")
    log(f"[setup] conversation: {conversation_id}")
    upload_started = time.monotonic()
    upload = backend.knowledgebase_upload_document(
        "scanner-sop.md", seed_data.SOP_DOCUMENT.encode("utf-8"))
    upload_seconds = round(time.monotonic() - upload_started, 1)
    log(f"[setup] SOP uploaded to knowledge base: {upload} "
        f"({upload_seconds}s incl. indexing poll)")

    inspector = InspectorAgent(backend, conversation_id)
    diagnostician = DiagnosticianAgent(backend, conversation_id)
    handover = HandoverAgent(backend, conversation_id)

    diagnoses = []
    fix_memory_ids = []
    for incident in seed_data.INCIDENTS:
        log(f"\n--- {incident.incident_id} | scanner {incident.scanner} "
            f"chute {incident.chute} | {incident.shift} ---")
        log(f"Operator: {incident.operator_note}")
        failure_class, confidence, evidence, _ = inspector.inspect(incident)
        log(f"Inspector: class={failure_class} "
            f"confidence={confidence:.2f}")
        for e in evidence:
            log(f"  evidence: {e}")
        diag = diagnostician.diagnose(incident, failure_class, confidence)
        diagnoses.append(diag)
        log(f"Diagnostician: path={diag.path} steps={diag.steps} "
            f"retrieved={diag.retrieved_chars} chars of context")
        log(f"  decision trace: {diag.decision_trace}")
        log(f"  action: {diag.action[:220]}")
        fix = seed_data.VERIFIED_FIXES[incident.incident_id]
        mid = diagnostician.record_verified_fix(
            incident, failure_class, fix)
        if mid:
            fix_memory_ids.append(mid)
        log(f"  verified fix stored as memory: {mid or '(id not returned)'}")

    log("\n--- Shift handover ---")
    report, digest, promoted = handover.generate_report(
        diagnoses, fix_memory_ids)
    log(report)
    log(f"[handover] artifact sha256: {digest}")
    log(f"[handover] promoted to shared knowledge: {len(promoted)} fix(es)")
    read_back = backend.artifact_get(digest, agent_id="sortonce-handover")
    log(f"[handover] artifact read-back: {len(read_back)} chars, "
        f"matches report: {read_back.strip() == report.strip()}")

    # ---- honest context-size metrics, measured on the actual seed data --
    raw_logs = "\n".join(seed_data.synthetic_shift_logs())
    recall_diag = diagnoses[1]  # incident 2, the recall moment
    metrics = {
        "raw_shift_log_lines": len(seed_data.synthetic_shift_logs()),
        "raw_shift_log_chars": len(raw_logs),
        "raw_shift_log_tokens_est": estimate_tokens(raw_logs),
        "retrieved_slice_chars": recall_diag.retrieved_chars,
        "retrieved_slice_tokens_est": estimate_tokens(
            "x" * recall_diag.retrieved_chars),
        "incident1_steps": diagnoses[0].steps,
        "incident2_steps": diagnoses[1].steps,
        "incident2_path": diagnoses[1].path,
        "sop_upload_state": upload.get("state"),
        "sop_upload_seconds": upload_seconds,
        "total_run_seconds": round(time.monotonic() - run_started, 1),
    }
    if metrics["retrieved_slice_chars"]:
        metrics["context_reduction_x"] = round(
            metrics["raw_shift_log_chars"]
            / metrics["retrieved_slice_chars"], 1)
    log("\n--- Context metrics (measured on this run's synthetic data) ---")
    log(f"Naive 'stuff all history': {metrics['raw_shift_log_lines']} raw "
        f"log lines = {metrics['raw_shift_log_chars']:,} chars "
        f"(~{metrics['raw_shift_log_tokens_est']:,} tokens est.)")
    log(f"Meko retrieved slice for incident 2: "
        f"{metrics['retrieved_slice_chars']:,} chars "
        f"(~{metrics['retrieved_slice_tokens_est']:,} tokens est.)")
    if "context_reduction_x" in metrics:
        log(f"Context reduction: {metrics['context_reduction_x']}x smaller")
    log(f"Diagnostic steps: incident 1 (no memory yet) = "
        f"{metrics['incident1_steps']}, incident 2 (recall) = "
        f"{metrics['incident2_steps']}")

    status = backend.selflearning_status()
    log(f"\n[self-learning] {str(status)[:300]}")
    return {"diagnoses": diagnoses, "metrics": metrics,
            "report": report, "artifact_hash": digest,
            "promoted": promoted, "backend_name": backend.name}


if __name__ == "__main__":
    run_demo()
