"""农技示范田试种包重排后端服务包。"""

from seedpacket.db_store import AgronomyLedger, resolve_sed_db_path
from seedpacket.pipeline import VarietyTrialPipeline
from seedpacket.seed_loader import load_sed_baseline_seed, load_sed_dirty_bundle

PACKAGE_NAME = "seedpacket"
SERVICE_TITLE = "农技示范田试种包重排"
DEFAULT_PORT = 18247
DEFAULT_ENDPOINT = "/api/v1/varieties"
METRIC_FIELD = "germination_rate"
METRIC_UNIT = "ratio"
ALT_METRIC_UNIT = "pct"
ZONE_FIELD = "crop_family"
ARCHETYPE_MODE = "diversity"
RESULT_COLLECTION_KEY = "recommended_varieties"


def describe_sed_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "AgronomyLedger",
    "VarietyTrialPipeline",
    "describe_sed_package",
    "load_sed_baseline_seed",
    "load_sed_dirty_bundle",
    "resolve_sed_db_path",
]
