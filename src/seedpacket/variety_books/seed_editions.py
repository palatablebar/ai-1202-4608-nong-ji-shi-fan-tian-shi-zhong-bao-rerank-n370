import json
from typing import Any, Dict, List, Sequence, Tuple

from seedpacket.variety_books.contracts import SeedBatchCatalogItem, SeedBatchRejectedRow

_SED_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def sed_validate_stage_rows(
    sed_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[SeedBatchCatalogItem], List[SeedBatchRejectedRow]]:
    sed_ok: List[SeedBatchCatalogItem] = []
    sed_bad: List[SeedBatchRejectedRow] = []
    sed_seen_keys = set()

    for sed_idx, sed_rec in enumerate(sed_raw_batch):
        if not isinstance(sed_rec, dict):
            sed_bad.append(SeedBatchRejectedRow(sed_idx, "", "SED_MALFORMED_ROW", "variety row must be dict"))
            continue
        sed_iid = str(sed_rec.get("seed_id", sed_rec.get("item_id", ""))).strip()
        sed_ttl = str(sed_rec.get("title", sed_rec.get("variety_title", ""))).strip()
        sed_zn = str(sed_rec.get("crop_family", sed_rec.get("zone", ""))).strip()
        sed_cd = str(sed_rec.get("spec_code", sed_rec.get("code", ""))).strip()

        if sed_iid.lower() in _SED_EMPTY_SENTINELS:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_MISSING_ID", "missing seed_id"))
            continue
        if sed_iid in sed_seen_keys:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_DUPLICATE_BATCH_ID", "duplicate seed_id"))
            continue
        if sed_ttl.lower() in _SED_EMPTY_SENTINELS or sed_zn.lower() in _SED_EMPTY_SENTINELS or sed_cd.lower() in _SED_EMPTY_SENTINELS:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_MISSING_REQUIRED_FIELD", "variety title/zone/code missing"))
            continue

        sed_rtags = sed_rec.get("tags", [])
        if not isinstance(sed_rtags, list) or not [t for t in sed_rtags if str(t).strip()]:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_EMPTY_TAGS", "variety tags empty"))
            continue
        sed_tags = tuple(str(t).strip() for t in sed_rtags if str(t).strip())

        try:
            sed_mv = float(sed_rec.get("germination_rate", sed_rec.get("base_metric", -1.0)))
            sed_sv = float(sed_rec.get("sed_base_score", sed_rec.get("base_score", -1.0)))
            sed_ep = max(1, int(sed_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_INVALID_NUMERIC", "invalid germination_rate or score"))
            continue

        if sed_mv < 0.0:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_NEGATIVE_METRIC", f"germination_rate {sed_mv} < 0"))
            continue
        if not (0.0 <= sed_sv <= 1.0):
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_SCORE_OUT_OF_RANGE", f"sed_base_score {sed_sv} out of range"))
            continue

        sed_ws = str(sed_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        sed_we = str(sed_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if sed_we <= sed_ws:
            sed_bad.append(SeedBatchRejectedRow(sed_idx, sed_iid, "SED_INVALID_WINDOW", "sed_win_end <= sed_win_start"))
            continue

        sed_std_keys = {
            "seed_id", "item_id", "title", "variety_title", "crop_family", "zone",
            "spec_code", "code", "tags", "germination_rate", "base_metric",
            "sed_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        sed_meta = dict(sed_rec.get("extra_meta", {})) if isinstance(sed_rec.get("extra_meta"), dict) else {}
        for sed_mk, sed_mv2 in sed_rec.items():
            if sed_mk not in sed_std_keys:
                sed_meta[sed_mk] = sed_mv2

        sed_seen_keys.add(sed_iid)
        sed_ok.append(
            SeedBatchCatalogItem(
                seed_id=sed_iid,
                variety_title=sed_ttl,
                crop_family=sed_zn,
                variety_code=sed_cd,
                sed_tags=sed_tags,
                germination_rate=sed_mv,
                sed_base_score=sed_sv,
                variety_exp_pos=sed_ep,
                variety_is_new=bool(sed_rec.get("is_new", False)),
                sed_win_start=sed_ws,
                sed_win_end=sed_we,
                sed_meta=sed_meta,
            )
        )
    return sed_ok, sed_bad


def sed_serialize_catalog(crop_packs: Sequence[SeedBatchCatalogItem]) -> str:
    sed_ord = sorted(crop_packs, key=lambda x: x.seed_id)
    return json.dumps([it.serialize_sed_item() for it in sed_ord], ensure_ascii=False, sort_keys=True)


def sed_deserialize_catalog(sed_blob: str) -> List[SeedBatchCatalogItem]:
    sed_raw = json.loads(sed_blob)
    sed_out: List[SeedBatchCatalogItem] = []
    for sed_e in sed_raw:
        sed_out.append(
            SeedBatchCatalogItem(
                seed_id=str(sed_e["seed_id"]),
                variety_title=str(sed_e["title"]),
                crop_family=str(sed_e["crop_family"]),
                variety_code=str(sed_e["spec_code"]),
                sed_tags=tuple(sed_e["tags"]),
                germination_rate=float(sed_e["germination_rate"]),
                sed_base_score=float(sed_e["sed_base_score"]),
                variety_exp_pos=int(sed_e.get("exposure_pos", 1)),
                variety_is_new=bool(sed_e.get("is_new", False)),
                sed_win_start=str(sed_e["window_start"]),
                sed_win_end=str(sed_e["window_end"]),
                sed_meta=dict(sed_e.get("extra_meta", {})),
            )
        )
    return sed_out
