import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from seedpacket.crop_normalizer.contracts import SeedBatchParsedQuery, SeedBatchTermRule
from seedpacket.crop_normalizer.agronomy_terms import (
    sed_build_equivalence_classes,
    sed_detect_rule_overlaps,
    sed_merge_dialog_context,
    sed_rewrite_with_spans,
    sed_select_best_rules,
)


class SeedBatchLexiconService:
    def __init__(self, sed_conn: sqlite3.Connection) -> None:
        self._sed_conn = sed_conn

    def current_sed_lex_gen(self) -> int:
        sed_row = self._sed_conn.execute(
            "SELECT sed_generation FROM sed_edition_ledger WHERE sed_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(sed_row[0]) if sed_row else 1

    def list_sed_rules(self) -> List[SeedBatchTermRule]:
        sed_rows = self._sed_conn.execute(
            "SELECT sed_rule_id, sed_alias_src, sed_canon_dst, sed_rule_prio, sed_equiv_grp, sed_eff_start, sed_eff_end "
            "FROM sed_lexicon_rules ORDER BY sed_rule_prio DESC, sed_rule_id ASC"
        ).fetchall()
        return [
            SeedBatchTermRule(
                sed_rule_id=r[0],
                sed_alias_src=r[1],
                sed_canon_dst=r[2],
                sed_rule_prio=int(r[3]),
                sed_equiv_grp=r[4],
                sed_eff_start=r[5],
                sed_eff_end=r[6],
            )
            for r in sed_rows
        ]

    def upsert_sed_rule(self, sed_payload: Dict[str, Any], sed_at: str) -> Dict[str, Any]:
        sed_rid = str(sed_payload.get("rule_id", "")).strip()
        sed_src = str(sed_payload.get("source", sed_payload.get("source_phrase", ""))).strip()
        sed_dst = str(sed_payload.get("canonical", sed_payload.get("canonical_phrase", ""))).strip()
        if not sed_rid or not sed_src or not sed_dst:
            raise ValueError("SED_INVALID_LEXICON_RULE")
        sed_prio = int(sed_payload.get("priority", 10))
        sed_grp = str(sed_payload.get("equiv_group", "")).strip()
        sed_es = str(sed_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        sed_ee = str(sed_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if sed_ee <= sed_es:
            raise ValueError("SED_INVALID_EFFECTIVE_WINDOW")
        with self._sed_conn:
            self._sed_conn.execute(
                "INSERT INTO sed_lexicon_rules "
                "(sed_rule_id, sed_alias_src, sed_canon_dst, sed_rule_prio, sed_equiv_grp, sed_eff_start, sed_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(sed_rule_id) DO UPDATE SET "
                "sed_alias_src=excluded.sed_alias_src, sed_canon_dst=excluded.sed_canon_dst, "
                "sed_rule_prio=excluded.sed_rule_prio, sed_equiv_grp=excluded.sed_equiv_grp, "
                "sed_eff_start=excluded.sed_eff_start, sed_eff_end=excluded.sed_eff_end",
                (sed_rid, sed_src, sed_dst, sed_prio, sed_grp, sed_es, sed_ee),
            )
            self._sed_conn.execute(
                "UPDATE sed_edition_ledger SET sed_generation = sed_generation + 1, sed_updated_at = ? WHERE sed_domain_slot = ?",
                (sed_at, "lexicon"),
            )
        sed_gen = self.current_sed_lex_gen()
        sed_ovs = sed_detect_rule_overlaps(self.list_sed_rules())
        return {
            "rule_id": sed_rid,
            "lexicon_generation": sed_gen,
            "overlap_count": len(sed_ovs),
            "overlaps": [o.serialize_sed_overlap() for o in sed_ovs],
        }

    def parse_sed_request(
        self,
        variety_query: str,
        sed_at: str,
        sed_history: Optional[Sequence[str]] = None,
    ) -> SeedBatchParsedQuery:
        sed_rules = self.list_sed_rules()
        sed_amap = sed_select_best_rules(sed_rules, sed_at)
        sed_ntxt, sed_rtxt, sed_sp, sed_exp = sed_rewrite_with_spans(variety_query, sed_amap)
        sed_carry = sed_merge_dialog_context(sed_exp, list(sed_history or ()))
        for sed_ct in sed_carry:
            if sed_ct not in sed_exp:
                sed_exp.append(sed_ct)
        sed_eq = sed_build_equivalence_classes(sed_rules)
        sed_ovs = sed_detect_rule_overlaps(sed_rules)
        return SeedBatchParsedQuery(
            variety_query=variety_query,
            sed_norm_query=sed_ntxt,
            sed_rewritten_query=sed_rtxt,
            sed_lex_gen=self.current_sed_lex_gen(),
            sed_spans=tuple(sed_sp),
            sed_terms=tuple(sed_exp),
            sed_equiv_map=sed_eq,
            sed_overlaps=tuple(sed_ovs),
            sed_carryover=sed_carry,
        )
