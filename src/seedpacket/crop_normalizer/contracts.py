from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class SeedBatchTermRule:
    sed_rule_id: str
    sed_alias_src: str
    sed_canon_dst: str
    sed_rule_prio: int
    sed_equiv_grp: str
    sed_eff_start: str
    sed_eff_end: str

    def serialize_sed_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.sed_rule_id,
            "source_phrase": self.sed_alias_src,
            "canonical_phrase": self.sed_canon_dst,
            "priority": self.sed_rule_prio,
            "equiv_group": self.sed_equiv_grp,
            "eff_start": self.sed_eff_start,
            "eff_end": self.sed_eff_end,
        }


@dataclass(frozen=True)
class SeedBatchTokenSpan:
    sed_surface: str
    sed_normalized: str
    sed_orig_start: int
    sed_orig_end: int
    sed_rewritten: str
    sed_rule_id: str = ""

    def serialize_sed_span(self) -> Dict[str, Any]:
        return {
            "surface": self.sed_surface,
            "normalized": self.sed_normalized,
            "orig_start": self.sed_orig_start,
            "orig_end": self.sed_orig_end,
            "rewritten": self.sed_rewritten,
            "rule_id": self.sed_rule_id,
        }


@dataclass(frozen=True)
class SeedBatchOverlapWarning:
    sed_alias_src: str
    sed_first_rule: str
    sed_second_rule: str
    sed_ov_start: str
    sed_ov_end: str

    def serialize_sed_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.sed_alias_src,
            "first_rule_id": self.sed_first_rule,
            "second_rule_id": self.sed_second_rule,
            "overlap_start": self.sed_ov_start,
            "overlap_end": self.sed_ov_end,
        }


@dataclass(frozen=True)
class SeedBatchParsedQuery:
    variety_query: str
    sed_norm_query: str
    sed_rewritten_query: str
    sed_lex_gen: int
    sed_spans: Tuple[SeedBatchTokenSpan, ...] = field(default_factory=tuple)
    sed_terms: Tuple[str, ...] = field(default_factory=tuple)
    sed_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    sed_overlaps: Tuple[SeedBatchOverlapWarning, ...] = field(default_factory=tuple)
    sed_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_sed_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.variety_query,
            "normalized_text": self.sed_norm_query,
            "rewritten_text": self.sed_rewritten_query,
            "lexicon_generation": self.sed_lex_gen,
            "spans": [sp.serialize_sed_span() for sp in self.sed_spans],
            "expanded_terms": list(self.sed_terms),
            "equivalence_classes": {k: list(v) for k, v in self.sed_equiv_map.items()},
            "overlaps": [ow.serialize_sed_overlap() for ow in self.sed_overlaps],
            "context_carryover": list(self.sed_carryover),
        }
