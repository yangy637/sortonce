"""Synthetic seed data for SortOnce.

Everything here is invented for the demo: scanner IDs, log lines, incident
notes. It is modelled on generic parcel-sorting operations (scan failures,
patrol notes, shift handover) and contains no real operator data.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

# Equipment SOP uploaded to the Meko knowledge base at demo start.
SOP_DOCUMENT = """# Sorting line scanner SOP (synthetic demo document)

## Scan failure classes
- DAMAGED_BARCODE: label torn, smudged, wet or partially missing. Route the
  parcel to manual keying; do not stop the line for a single parcel.
- BAD_POSTURE: parcel tilted, overlapping another parcel, or label facing
  away from the scanner tunnel. Re-induct the parcel label-up.
- DIRTY_SCANNER_HEAD: read rate on ONE scanner drops across many unrelated
  parcels while neighbouring scanners stay healthy. Inspect the scanner
  window for dust film or tape residue before changing any settings.
- UNRECOGNIZED: code format not in the routing table (foreign label, test
  label, or new customer prefix). Hold for supervisor routing update.

## Escalation rule
If a single scanner's read rate falls more than 10 points below its shift
baseline for over 5 minutes, open an equipment incident instead of treating
parcels one by one.
"""


@dataclass
class Incident:
    incident_id: str
    scanner: str
    chute: str
    shift: str
    operator_note: str
    signals: dict = field(default_factory=dict)
    log_excerpt: list = field(default_factory=list)


# Incident 1: first occurrence. No prior memory exists, so the Diagnostician
# must work it out from the SOP + signals, then store the verified fix.
INCIDENT_1 = Incident(
    incident_id="INC-2026-1201",
    scanner="S3",
    chute="7",
    shift="night shift, day 1",
    operator_note=(
        "Scanner S3 suddenly missing lots of parcels. Neighbouring scanners "
        "S2 and S4 look fine. Parcels themselves look normal, labels intact."
    ),
    signals={
        "read_rate_before": 98.2,
        "read_rate_now": 71.4,
        "minutes_degraded": 18,
        "label_condition": "intact",
        "posture": "normal",
        "neighbour_scanners_healthy": True,
    },
    log_excerpt=[
        "02:14:03 S3 chute7 parcel=P-88412 result=NO_READ",
        "02:14:05 S3 chute7 parcel=P-88413 result=NO_READ",
        "02:14:07 S2 chute5 parcel=P-88414 result=OK code=YT-5521",
        "02:14:09 S3 chute7 parcel=P-88415 result=NO_READ",
        "02:14:12 S4 chute9 parcel=P-88416 result=OK code=SF-9017",
    ],
)

# Incident 2: same fault, two days later, different shift/operator. This is
# the "never solve it twice" moment: recall must beat re-diagnosis.
INCIDENT_2 = Incident(
    incident_id="INC-2026-1203",
    scanner="S3",
    chute="12",
    shift="day shift, day 3",
    operator_note=(
        "S3 read rate dropping again since about 09:40. Labels look fine, "
        "parcels are inducted properly. Other scanners unaffected."
    ),
    signals={
        "read_rate_before": 97.9,
        "read_rate_now": 73.1,
        "minutes_degraded": 12,
        "label_condition": "intact",
        "posture": "normal",
        "neighbour_scanners_healthy": True,
    },
    log_excerpt=[
        "09:41:22 S3 chute12 parcel=P-90177 result=NO_READ",
        "09:41:25 S3 chute12 parcel=P-90178 result=NO_READ",
        "09:41:28 S2 chute5 parcel=P-90179 result=OK code=YT-5521",
        "09:41:31 S3 chute12 parcel=P-90180 result=NO_READ",
    ],
)

# Incident 3: a different class, resolved from the SOP in the knowledge base.
INCIDENT_3 = Incident(
    incident_id="INC-2026-1203B",
    scanner="S2",
    chute="5",
    shift="day shift, day 3",
    operator_note=(
        "One parcel keeps failing on S2. Label is torn across the barcode "
        "and wet. Everything else on S2 reads fine."
    ),
    signals={
        "read_rate_before": 98.6,
        "read_rate_now": 98.4,
        "minutes_degraded": 1,
        "label_condition": "torn_and_wet",
        "posture": "normal",
        "neighbour_scanners_healthy": True,
    },
    log_excerpt=[
        "10:05:11 S2 chute5 parcel=P-90201 result=NO_READ",
        "10:05:40 S2 chute5 parcel=P-90201 result=NO_READ retry=1",
    ],
)

INCIDENTS = [INCIDENT_1, INCIDENT_2, INCIDENT_3]

# Verified outcome of incident 1, recorded after the fix worked. In a live
# deployment this text comes from the technician confirming the result.
INCIDENT_1_VERIFIED_FIX = (
    "VERIFIED FIX (from INC-2026-1201) for dirty scanner head on S3: "
    "a dust film on the scanner "
    "window caused the read-rate drop from 98.2% to 71.4%. Cleaning the "
    "window with a lint-free wipe and recalibrating restored read rate to "
    "98.0% within 6 minutes. Do not change decoder settings for this "
    "signature; check the window first."
)

INCIDENT_2_VERIFIED_FIX = (
    "VERIFIED FIX confirmed again on S3: same dirty scanner head signature, "
    "lint-free wipe + recalibration restored read rate from 73.1% to 97.8% "
    "in 4 minutes, using the recalled procedure from INC-2026-1201."
)

INCIDENT_3_VERIFIED_FIX = (
    "VERIFIED FIX for damaged barcode: parcel routed to manual keying per "
    "SOP; line kept running. No equipment fault."
)

VERIFIED_FIXES = {
    INCIDENT_1.incident_id: INCIDENT_1_VERIFIED_FIX,
    INCIDENT_2.incident_id: INCIDENT_2_VERIFIED_FIX,
    INCIDENT_3.incident_id: INCIDENT_3_VERIFIED_FIX,
}


def synthetic_shift_logs(n_lines: int = 720, seed: int = 42) -> list:
    """Deterministic synthetic raw scan log (one busy shift).

    Used for the honest context-size comparison: this is the pile of raw
    history a naive agent would stuff into its prompt.
    """
    rng = random.Random(seed)
    scanners = ["S1", "S2", "S3", "S4"]
    codes = ["YT-5521", "SF-9017", "ZT-3310", "YD-7788", "JD-1204"]
    lines = []
    for i in range(n_lines):
        hh = 8 + (i * 37) // 3600
        mm = ((i * 37) % 3600) // 60
        ss = (i * 37) % 60
        scanner = scanners[i % 4]
        chute = 3 + (i % 10)
        parcel = 88000 + i
        if rng.random() < 0.03:
            result = "NO_READ"
            lines.append(
                f"{hh:02d}:{mm:02d}:{ss:02d} {scanner} chute{chute} "
                f"parcel=P-{parcel} result={result}"
            )
        else:
            lines.append(
                f"{hh:02d}:{mm:02d}:{ss:02d} {scanner} chute{chute} "
                f"parcel=P-{parcel} result=OK code={rng.choice(codes)}"
            )
    return lines
