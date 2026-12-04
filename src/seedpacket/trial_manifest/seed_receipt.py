import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from seedpacket.trial_manifest.contracts import SeedBatchEditionVector, SeedBatchReceiptCheck


def sed_compute_edition_digest(sed_editions: SeedBatchEditionVector, sed_iids: Sequence[str], sed_outc: str) -> str:
    sed_body = json.dumps(
        {"editions": sed_editions.serialize_sed_editions(), "items": list(sed_iids), "outcome": sed_outc, "pkg": "seedpacket"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(sed_body.encode("utf-8")).hexdigest()[:24]


def sed_build_receipt_id(sed_at: str, variety_query: str, sed_dig: str) -> str:
    sed_seed = f"{sed_at}|{variety_query}|{sed_dig}|TRL"
    return "TRL-" + hashlib.sha256(sed_seed.encode("utf-8")).hexdigest()[:12].upper()


def sed_compare_editions(
    sed_receipt_id: str,
    sed_bound: SeedBatchEditionVector,
    sed_live: SeedBatchEditionVector,
) -> SeedBatchReceiptCheck:
    sed_bm = sed_bound.serialize_sed_editions()
    sed_lm = sed_live.serialize_sed_editions()
    sed_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if sed_bm[sl] != sed_lm[sl]]
    if sed_diffs:
        return SeedBatchReceiptCheck(
            sed_receipt_id=sed_receipt_id,
            sed_valid=False,
            sed_block_reason="SED_STALE_EDITION_MISMATCH",
            sed_mismatched=tuple(sed_diffs),
            sed_bound_ed=sed_bm,
            sed_live_ed=sed_lm,
        )
    return SeedBatchReceiptCheck(
        sed_receipt_id=sed_receipt_id,
        sed_valid=True,
        sed_block_reason="SED_RECEIPT_VALID",
        sed_mismatched=(),
        sed_bound_ed=sed_bm,
        sed_live_ed=sed_lm,
    )


def sed_atomic_write_json(sed_dst: Path, sed_payload: Dict[str, object]) -> Path:
    sed_dst.parent.mkdir(parents=True, exist_ok=True)
    sed_tmp = sed_dst.with_suffix(sed_dst.suffix + ".tmp")
    sed_tmp.write_text(json.dumps(sed_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(sed_tmp, sed_dst)
    return sed_dst
