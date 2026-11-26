"""Runtime domain vocabulary.

A general-purpose ontology platform cannot ship a fixed list of business
objects. Any built-in table of terms ("contract" means 合同) silently makes the
platform a single-industry product: the first customer in a domain nobody
anticipated gets worse object detection, worse labels and wrong fallbacks.

So the vocabulary is derived at runtime from assets the platform already owns:

1. Business objects of the relevant ontologies (code, name, description).
2. Business attributes, for column level naming.
3. Industry blueprints, including user imported ones.

Nothing here contains industry terms. Domain knowledge enters through
blueprints and scanned metadata, both of which are user maintainable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from .context import PlatformDb
from .database import connect
from .industry_blueprints import list_industry_blueprints
from .schema import table_exists


@dataclass(frozen=True)
class ObjectTerm:
    """One business object as the language layer sees it."""

    ontology_id: int
    code: str
    name: str
    description: str = ""
    data_source_id: Optional[int] = None
    source_table: str = ""
    instance_count_hint: int = 0
    aliases: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return self.name or self.code


@dataclass
class DomainVocabulary:
    """The set of business terms currently modelled in the platform."""

    objects: tuple[ObjectTerm, ...] = field(default_factory=tuple)
    attribute_labels: dict[str, str] = field(default_factory=dict)

    # -- Lookups --

    def label_for(self, object_code: str) -> str:
        for term in self.objects:
            if term.code == object_code:
                return term.label
        return object_code

    def codes(self) -> tuple[str, ...]:
        return tuple(term.code for term in self.objects)

    def get(self, object_code: str) -> Optional[ObjectTerm]:
        for term in self.objects:
            if term.code == object_code:
                return term
        return None

    def attribute_label(self, column_name: str) -> str:
        return self.attribute_labels.get(column_name, "")

    # -- Detection --

    def detect(self, text: str) -> Optional[ObjectTerm]:
        match = self.detect_match(text)
        return match[0] if match is not None else None

    def detect_match(self, text: str) -> Optional[tuple[ObjectTerm, str, str]]:
        """Find the business object a question refers to.

        Matching is ordered from most to least specific: an explicit code, then
        the display label, then a registered alias, then the source table. Longer
        labels and aliases are tried first so "付款计划" is preferred over a
        hypothetical "付款". The returned kind is what the preview shows: a match
        through a deprecated department term should not look like a canonical one.
        """
        if not text:
            return None
        lowered = text.lower()

        for term in sorted(self.objects, key=lambda item: len(item.code), reverse=True):
            if term.code and re.search(rf"\b{re.escape(term.code)}\b", lowered):
                return term, "code", term.code

        for term in sorted(self.objects, key=lambda item: len(item.name or ""), reverse=True):
            if term.name and term.name in text:
                return term, "name", term.name

        alias_candidates = [
            (len(alias), term, alias)
            for term in self.objects
            for alias in term.aliases
            if alias and alias.lower() in lowered
        ]
        if alias_candidates:
            # Longest alias wins; equal lengths keep the vocabulary's stable order rather
            # than the accidental order of a set or dictionary.
            _, term, alias = max(alias_candidates, key=lambda item: item[0])
            return term, "alias", alias

        # Fall back to the source table name, which is what a technical user
        # may well type instead of the business label.
        for term in sorted(self.objects, key=lambda item: len(item.source_table or ""), reverse=True):
            if term.source_table and term.source_table.lower() in lowered:
                return term, "table", term.source_table

        return None

    def default_object(self) -> Optional[ObjectTerm]:
        """The object to assume when a question names none.

        Preference goes to the object with the most relationships and rules,
        which is computed by the caller and passed in as a hint. Falling back to
        a fixed code such as "contract" would be a domain assumption.
        """
        if not self.objects:
            return None
        return max(self.objects, key=lambda term: (term.instance_count_hint, term.code))


def load_vocabulary(
    platform_db: PlatformDb,
    ontology_id: int | None = None,
    data_source_id: int | None = None,
) -> DomainVocabulary:
    """Build the vocabulary from modelled ontology assets.

    Narrowing by ontology or data source keeps detection scoped to the systems
    the caller is actually working with.
    """
    filters: list[str] = []
    params: list[Any] = []
    if ontology_id is not None:
        filters.append("bo.ontology_id = ?")
        params.append(ontology_id)
    if data_source_id is not None:
        filters.append("st.data_source_id = ?")
        params.append(data_source_id)
    where = f"where {' and '.join(filters)}" if filters else ""

    with connect(platform_db) as conn:
        rows = conn.execute(
            f"""
            select bo.ontology_id, bo.code, bo.name, bo.description,
                   st.data_source_id, st.table_name,
                   (select count(*) from business_relation br
                     where br.source_object_id = bo.id or br.target_object_id = bo.id) as relation_count,
                   (select count(*) from business_rule r
                     where r.ontology_id = bo.ontology_id and r.scope_object_code = bo.code) as rule_count
            from business_object bo
            left join source_table st on st.id = bo.source_table_id
            {where}
            order by bo.ontology_id desc, bo.code
            """,
            params,
        ).fetchall()

        attribute_rows = conn.execute(
            f"""
            select distinct sc.column_name, ba.name
            from business_attribute ba
            join business_object bo on bo.id = ba.object_id
            left join source_column sc on sc.id = ba.source_column_id
            left join source_table st on st.id = bo.source_table_id
            {where}
            """,
            params,
        ).fetchall()

        alias_map: dict[tuple[int, str], list[str]] = {}
        data_source_ids = {int(row["data_source_id"]) for row in rows if row["data_source_id"] is not None}
        if data_source_ids and table_exists(conn, "glossary_term"):
            placeholders = ",".join("?" for _ in data_source_ids)
            alias_rows = conn.execute(
                f"""
                select data_source_id, object_code, term
                from glossary_term
                where status = 'active' and data_source_id in ({placeholders})
                order by weight desc, length(term) desc, id
                """,
                tuple(sorted(data_source_ids)),
            ).fetchall()
            for alias_row in alias_rows:
                key = (int(alias_row["data_source_id"]), str(alias_row["object_code"]))
                alias_map.setdefault(key, []).append(str(alias_row["term"]))

    objects = tuple(
        ObjectTerm(
            ontology_id=int(row["ontology_id"]),
            code=row["code"],
            name=row["name"] or row["code"],
            description=row["description"] or "",
            data_source_id=row["data_source_id"],
            source_table=row["table_name"] or "",
            # Richer objects (more relations and rules) are better defaults than
            # an arbitrary alphabetical first pick.
            instance_count_hint=int(row["relation_count"] or 0) + int(row["rule_count"] or 0),
            aliases=tuple(
                alias_map.get(
                    (int(row["data_source_id"]), str(row["code"])),
                    [],
                )
            )
            if row["data_source_id"] is not None
            else (),
        )
        for row in rows
    )

    attribute_labels = {row["column_name"]: row["name"] for row in attribute_rows if row["column_name"] and row["name"]}
    return DomainVocabulary(objects=objects, attribute_labels=attribute_labels)


def blueprint_attribute_labels(platform_db: PlatformDb) -> dict[str, str]:
    """Column labels contributed by every registered industry blueprint.

    Used while generating a first draft, before business attributes exist.
    """
    labels: dict[str, str] = {}
    for blueprint in list_industry_blueprints(platform_db):
        hints = blueprint.get("attributeHints") or {}
        if isinstance(hints, dict):
            for column, label in hints.items():
                labels.setdefault(str(column), str(label))
    return labels


def blueprint_object_labels(platform_db: PlatformDb) -> dict[str, str]:
    """Object labels contributed by every registered industry blueprint."""
    labels: dict[str, str] = {}
    for blueprint in list_industry_blueprints(platform_db):
        hints = blueprint.get("objectHints") or {}
        if isinstance(hints, dict):
            for code, label in hints.items():
                labels.setdefault(str(code), str(label))
    return labels


def default_object_code_for_ontology(platform_db: PlatformDb, ontology_id: int) -> str:
    """The most connected business object of an ontology.

    Used as an implicit scope when an imported artefact does not name one.
    """
    vocabulary = load_vocabulary(platform_db, ontology_id=ontology_id)
    term = vocabulary.default_object()
    return term.code if term is not None else ""
