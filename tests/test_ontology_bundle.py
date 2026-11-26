"""A portable model round trip that never carries secrets or silently drops source bindings."""

from __future__ import annotations

import copy
import importlib
import json
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient
from ontology_platform.auth import create_user
from ontology_platform.bootstrap import prepare_database
from ontology_platform.cli import main
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import bulk_review_semantic_mappings, publish_ontology
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.ontology import generate_ontology_draft
from ontology_platform.ontology_bundle import (
    BUNDLE_FORMAT,
    BundleError,
    export_ontology_bundle,
    import_ontology_bundle,
)
from ontology_platform.sample_data import create_contract_sample_db
from ontology_platform.value_mapping import register_value_mapping
from ontology_platform.workflow_permission import create_role

PASSWORD = "bundle-test-password"


@pytest.fixture
def bundle_fixture(tmp_path):
    source_platform = tmp_path / "source-platform.sqlite3"
    source_rows = tmp_path / "source-business.sqlite3"
    target_platform = tmp_path / "target-platform.sqlite3"
    target_rows = tmp_path / "target-business.sqlite3"
    initialize_platform_db(source_platform)
    initialize_platform_db(target_platform)
    with connect(source_platform) as conn:
        prepare_database(conn)
    with connect(target_platform) as conn:
        prepare_database(conn)
    create_contract_sample_db(source_rows)
    shutil.copy(source_rows, target_rows)

    source_db = register_data_source(source_platform, "合同生产库", "sqlite", str(source_rows), domain="合同管理")
    scan_data_source(source_platform, source_db.id)
    ontology_id = generate_ontology_draft(source_platform, source_db.id)["id"]
    with connect(source_platform) as conn:
        conn.execute(
            "update business_object set description = ? where ontology_id = ? and code = 'contract'",
            ("合同主对象。\n包含有效性与金额约束。", ontology_id),
        )
        conn.execute(
            "update business_rule set natural_language = ?, depends_on = ?"
            " where ontology_id = ? and code = 'effective_contract_signed'",
            (
                "已生效合同必须有签订日期。\n空日期会被阻断。",
                json.dumps(["contract_amount_positive"], ensure_ascii=False),
                ontology_id,
            ),
        )
    register_value_mapping(
        source_platform,
        ontology_id,
        "contract",
        "status",
        "effective",
        "生效中",
        actor="expert",
    )
    bulk_review_semantic_mappings(source_platform, ontology_id, "confirmed", "expert")
    publish_ontology(source_platform, ontology_id, "publisher")

    target_db = register_data_source(target_platform, "合同目标库", "sqlite", str(target_rows), domain="合同管理")
    scan_data_source(target_platform, target_db.id)
    return {
        "source_platform": source_platform,
        "target_platform": target_platform,
        "source_rows": source_rows,
        "target_rows": target_rows,
        "source_ontology_id": ontology_id,
        "target_data_source_id": target_db.id,
    }


def _bundle(fixture):
    return export_ontology_bundle(fixture["source_platform"], fixture["source_ontology_id"])


def _bindings(bundle, fixture):
    return {source["key"]: fixture["target_data_source_id"] for source in bundle["sources"]}


def _counts(db):
    with connect(db) as conn:
        return {
            table: conn.execute(f"select count(*) from {table}").fetchone()[0]
            for table in (
                "ontology",
                "business_object",
                "business_attribute",
                "business_relation",
                "business_rule",
                "semantic_mapping",
                "audit_log",
            )
        }


def _core_snapshot(db, ontology_id):
    with connect(db) as conn:
        objects = [
            {
                "code": row["code"],
                "name": row["name"],
                "description": row["description"],
                "parent": row["parent_object_code"],
                "sourceTable": conn.execute(
                    "select table_name from source_table where id = ?", (row["source_table_id"],)
                ).fetchone()["table_name"]
                if row["source_table_id"]
                else "",
                "resolver": row["resolver_spec"],
            }
            for row in conn.execute("select * from business_object where ontology_id = ? order by code", (ontology_id,))
        ]
        attributes = [
            {
                "object": row["object_code"],
                "code": row["code"],
                "name": row["name"],
                "dataType": row["data_type"],
                "required": bool(row["required"]),
                "derived": row["derived_expression"],
                "unit": row["unit"],
                "source": f"{row['table_name']}.{row['column_name']}" if row["column_name"] else "",
            }
            for row in conn.execute(
                """
                select ba.*, bo.code object_code, sc.column_name, st.table_name
                from business_attribute ba
                join business_object bo on bo.id = ba.object_id
                left join source_column sc on sc.id = ba.source_column_id
                left join source_table st on st.id = sc.source_table_id
                where bo.ontology_id = ?
                order by bo.code, ba.code
                """,
                (ontology_id,),
            )
        ]
        relations = [
            {
                "code": row["code"],
                "name": row["name"],
                "source": row["source_code"],
                "target": row["target_code"],
                "relationType": row["relation_type"],
                "cardinality": row["cardinality"],
                "relationKind": row["relation_kind"],
                "optional": bool(row["optional"]),
                "junction": row["junction_table"],
            }
            for row in conn.execute(
                """
                select br.*, so.code source_code, tobj.code target_code
                from business_relation br
                join business_object so on so.id = br.source_object_id
                join business_object tobj on tobj.id = br.target_object_id
                where br.ontology_id = ?
                order by br.code
                """,
                (ontology_id,),
            )
        ]
        rules = [
            {
                key: row[key]
                for key in (
                    "code",
                    "name",
                    "rule_type",
                    "scope_object_code",
                    "expression",
                    "severity",
                    "natural_language",
                    "status",
                    "priority",
                    "category",
                    "effective_start",
                    "effective_end",
                    "depends_on",
                    "overrides",
                )
            }
            for row in conn.execute("select * from business_rule where ontology_id = ? order by code", (ontology_id,))
        ]
    return {"objects": objects, "attributes": attributes, "relations": relations, "rules": rules}


def test_export_is_published_only_and_contains_no_source_rows_or_connection(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    encoded = json.dumps(bundle, ensure_ascii=False)
    assert bundle["format"] == BUNDLE_FORMAT
    assert bundle["formatVersion"] == 2
    assert bundle["scope"] == "full-model"
    with connect(bundle_fixture["source_platform"]) as conn:
        expected_counts = {
            "sources": 1,
            "objects": conn.execute(
                "select count(*) from business_object where ontology_id = ?",
                (bundle_fixture["source_ontology_id"],),
            ).fetchone()[0],
            "attributes": conn.execute(
                "select count(*) from business_attribute ba"
                " join business_object bo on bo.id = ba.object_id where bo.ontology_id = ?",
                (bundle_fixture["source_ontology_id"],),
            ).fetchone()[0],
            "valueTypes": 0,
            "metrics": 0,
            "operationTypes": 0,
            "relations": conn.execute(
                "select count(*) from business_relation where ontology_id = ?",
                (bundle_fixture["source_ontology_id"],),
            ).fetchone()[0],
            "rules": conn.execute(
                "select count(*) from business_rule where ontology_id = ?",
                (bundle_fixture["source_ontology_id"],),
            ).fetchone()[0],
            "mappings": conn.execute(
                "select count(*) from semantic_mapping where ontology_id = ?",
                (bundle_fixture["source_ontology_id"],),
            ).fetchone()[0],
            "axioms": 0,
            "eventTypes": 0,
            "aggregates": 0,
            "crossSourceLinks": 0,
            "workflows": 0,
            "permissionPolicies": 0,
            "knowledgeDocuments": 0,
            "knowledgeEntries": 0,
        }
    assert bundle["counts"] == expected_counts
    assert bundle["counts"]["objects"] == 4
    assert bundle["counts"]["attributes"] == 28
    assert bundle["counts"]["relations"] == 3
    assert bundle["counts"]["mappings"] == 33
    assert str(bundle_fixture["source_rows"]) not in encoded
    assert "华东能源集团" not in encoded
    assert "connection" not in encoded.lower()
    assert "password" not in encoded.lower()
    contract = next(item for item in bundle["objects"] if item["code"] == "contract")
    assert contract["description"] == "合同主对象。\n包含有效性与金额约束。"
    assert bundle["sources"][0]["name"] == "合同生产库"

    with connect(bundle_fixture["source_platform"]) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (bundle_fixture["source_ontology_id"],))
    with pytest.raises(BundleError, match="仅已发布本体") as caught:
        export_ontology_bundle(bundle_fixture["source_platform"], bundle_fixture["source_ontology_id"])
    assert caught.value.status == 409


def test_import_preserves_semantics_remaps_ids_and_requires_mapping_review(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    result = import_ontology_bundle(
        bundle_fixture["target_platform"],
        bundle,
        version="2.0.0",
        source_bindings=_bindings(bundle, bundle_fixture),
        actor="expert",
        name="合同迁移版",
        domain="合同管理",
    )
    imported = result["ontologyId"]
    assert result["status"] == "draft"
    assert result["counts"] == bundle["counts"]
    assert result["warnings"] == []
    assert _core_snapshot(bundle_fixture["target_platform"], imported) == _core_snapshot(
        bundle_fixture["source_platform"], bundle_fixture["source_ontology_id"]
    )

    with connect(bundle_fixture["target_platform"]) as conn:
        ontology = conn.execute("select * from ontology where id = ?", (imported,)).fetchone()
        mappings = conn.execute(
            "select status, target_ref, source_ref, evidence, reviewer from semantic_mapping"
            " where ontology_id = ? order by source_ref, target_ref",
            (imported,),
        ).fetchall()
        source_table = conn.execute(
            "select data_source_id from source_table where id ="
            " (select source_table_id from business_object where ontology_id = ? and code = 'contract')",
            (imported,),
        ).fetchone()
        audit = conn.execute("select actor, detail from audit_log where action = 'import_ontology_bundle'").fetchone()
    assert (ontology["name"], ontology["version"], ontology["status"]) == ("合同迁移版", "2.0.0", "draft")
    assert {row["status"] for row in mappings} == {"pending"}
    assert all("由模型包导入，需按目标数据源重新审核。" in row["evidence"] for row in mappings)
    assert all(row["reviewer"] == "" for row in mappings)
    assert any(row["target_ref"].startswith("business_object:") for row in mappings)
    assert any(row["source_ref"] == "contract.status" for row in mappings)
    assert source_table["data_source_id"] == bundle_fixture["target_data_source_id"]
    assert audit["actor"] == "expert"
    detail = json.loads(audit["detail"])
    assert detail["objects"] == bundle["counts"]["objects"]
    assert detail["mappings"] == bundle["counts"]["mappings"]


def test_full_model_bundle_carries_extensions_workflows_knowledge_and_permissions(bundle_fixture, tmp_path):
    secondary_source = tmp_path / "crm.sqlite3"
    with sqlite3.connect(secondary_source) as conn:
        conn.execute("create table crm_customer (name text primary key, tax_no text, industry text)")
        conn.execute("insert into crm_customer values ('华东能源集团', '91310000', 'energy')")
    secondary_target = tmp_path / "crm-target.sqlite3"
    shutil.copy(secondary_source, secondary_target)
    source_secondary = register_data_source(
        bundle_fixture["source_platform"], "CRM", "sqlite", str(secondary_source), domain="客户"
    )
    scan_data_source(bundle_fixture["source_platform"], source_secondary.id)
    target_secondary = register_data_source(
        bundle_fixture["target_platform"], "CRM target", "sqlite", str(secondary_target), domain="客户"
    )
    scan_data_source(bundle_fixture["target_platform"], target_secondary.id)

    role = create_role(bundle_fixture["source_platform"], "contract_reader", "合同读者", "只读合同")
    create_role(bundle_fixture["target_platform"], "contract_reader", "合同读者", "只读合同")
    with connect(bundle_fixture["source_platform"]) as conn:
        conn.execute("update ontology set status = 'draft' where id = ?", (bundle_fixture["source_ontology_id"],))
        conn.execute(
            "insert into ontology_axiom (ontology_id, code, kind, subject, object, note)"
            " values (?, 'customer_invoice_disjoint', 'disjoint_types', 'customer', 'invoice', '客户与发票不共享实例')",
            (bundle_fixture["source_ontology_id"],),
        )
        conn.execute(
            "insert into business_event_type"
            " (ontology_id, object_code, code, name, category, payload_fields, description)"
            " values (?, 'contract', 'signed', '已签署', 'state_change', '[\"signedAt\"]', '合同签署事件')",
            (bundle_fixture["source_ontology_id"],),
        )
        conn.execute(
            "insert into cross_object_aggregate"
            " (ontology_id, scope_object_code, name, function, target_table, target_column,"
            "  group_column, value_column, target_data_source_id, description)"
            " values (?, 'customer', 'crm_rows', 'count', 'crm_customer', 'name', 'industry', '', ?, 'CRM 行数')",
            (bundle_fixture["source_ontology_id"], source_secondary.id),
        )
        conn.execute(
            "insert into cross_source_link"
            " (ontology_id, name, primary_object_code, secondary_data_source_id,"
            "  secondary_table, match_keys, prefix, merge_strategy, require_unique, description)"
            " values (?, 'customer_crm', 'customer', ?, 'crm_customer',"
            " ?, 'crm_', 'conflict', 1, '客户主数据对应')",
            (
                bundle_fixture["source_ontology_id"],
                source_secondary.id,
                json.dumps(
                    [
                        {
                            "primaryColumn": "customer_name",
                            "secondaryColumn": "name",
                            "normalize": True,
                        }
                    ],
                    ensure_ascii=False,
                ),
            ),
        )
        conn.execute(
            "insert into workflow_definition"
            " (ontology_id, object_code, name, description, initial_state, status)"
            " values (?, 'contract', '合同审批', '迁移工作流', 'draft', 'active')",
            (bundle_fixture["source_ontology_id"],),
        )
        workflow_id = conn.execute("select last_insert_rowid() as id").fetchone()["id"]
        conn.executemany(
            "insert into workflow_state"
            " (workflow_id, code, name, description, is_terminal, color, sort_order)"
            " values (?, ?, ?, '', ?, '#666666', ?)",
            [
                (workflow_id, "draft", "草稿", 0, 1),
                (workflow_id, "approved", "已批准", 1, 2),
            ],
        )
        conn.execute(
            "insert into workflow_transition"
            " (workflow_id, from_state, to_state, action_code, name, guard_expression,"
            "  requires_review, review_role, sort_order)"
            " values (?, 'draft', 'approved', 'approve', '批准', 'amount > 0', 1, 'business_expert', 1)",
            (workflow_id,),
        )
        conn.execute(
            "insert into permission_policy"
            " (role_id, object_code, can_read, can_write, can_execute, can_delete,"
            "  filter_expression, description, ontology_id)"
            " values (?, 'contract', 1, 0, 0, 0, 'amount > 0', '迁移策略', ?)",
            (role["id"], bundle_fixture["source_ontology_id"]),
        )
        conn.execute(
            "insert into knowledge_document"
            " (ontology_id, title, source_name, content_hash, chunk_count, status, uploaded_by)"
            " values (?, '合同制度', 'policy.txt', 'bundle-policy-hash', 1, 'confirmed', 'expert')",
            (bundle_fixture["source_ontology_id"],),
        )
        document_id = conn.execute("select last_insert_rowid() as id").fetchone()["id"]
        conn.execute(
            "insert into knowledge_entry"
            " (document_id, ontology_id, ordinal, citation, heading, content,"
            "  object_code, rule_code, status, reviewer, reviewed_at, token_summary)"
            " values (?, ?, 1, '第一条', '审批', '金额需审批。', 'contract', '', 'confirmed', 'expert',"
            " '2026-01-01 00:00:00', '{}')",
            (document_id, bundle_fixture["source_ontology_id"]),
        )
        conn.execute("update ontology set status = 'published' where id = ?", (bundle_fixture["source_ontology_id"],))

    bundle = _bundle(bundle_fixture)
    assert bundle["formatVersion"] == 2
    assert bundle["scope"] == "full-model"
    assert bundle["counts"]["sources"] == 2
    for section in (
        "axioms",
        "eventTypes",
        "aggregates",
        "crossSourceLinks",
        "workflows",
        "permissionPolicies",
        "knowledgeDocuments",
        "knowledgeEntries",
    ):
        assert bundle["counts"][section] == 1, section
    assert bundle["knowledgeDocuments"][0]["entries"][0]["content"] == "金额需审批。"

    with connect(bundle_fixture["target_platform"]) as conn:
        target_source_ids = {row["name"]: int(row["id"]) for row in conn.execute("select id, name from data_source")}
    bindings = {
        item["key"]: target_source_ids["CRM target" if item["name"] == "CRM" else "合同目标库"]
        for item in bundle["sources"]
    }
    result = import_ontology_bundle(
        bundle_fixture["target_platform"],
        bundle,
        version="2.1.0",
        source_bindings=bindings,
        actor="expert",
        name="完整迁移",
    )
    imported = result["ontologyId"]
    assert result["counts"]["axioms"] == 1
    assert result["counts"]["knowledgeEntries"] == 1
    assert result["warnings"] == []

    with connect(bundle_fixture["target_platform"]) as conn:
        assert (
            conn.execute(
                "select count(*) from ontology_axiom where ontology_id = ? and code = 'customer_invoice_disjoint'",
                (imported,),
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("select category from business_event_type where ontology_id = ?", (imported,)).fetchone()[
                "category"
            ]
            == "state_change"
        )
        aggregate = conn.execute(
            "select target_data_source_id, target_table from cross_object_aggregate where ontology_id = ?",
            (imported,),
        ).fetchone()
        assert aggregate["target_data_source_id"] == target_secondary.id
        assert aggregate["target_table"] == "crm_customer"
        link = conn.execute(
            "select secondary_data_source_id, match_keys from cross_source_link where ontology_id = ?",
            (imported,),
        ).fetchone()
        assert link["secondary_data_source_id"] == target_secondary.id
        assert json.loads(link["match_keys"])[0]["secondaryColumn"] == "name"
        workflow = conn.execute(
            "select id, initial_state from workflow_definition where ontology_id = ?", (imported,)
        ).fetchone()
        assert workflow["initial_state"] == "draft"
        assert (
            conn.execute(
                "select guard_expression from workflow_transition where workflow_id = ?",
                (workflow["id"],),
            ).fetchone()["guard_expression"]
            == "amount > 0"
        )
        policy = conn.execute(
            "select can_read, filter_expression from permission_policy where ontology_id = ?", (imported,)
        ).fetchone()
        assert bool(policy["can_read"]) is True
        assert policy["filter_expression"] == "amount > 0"
        entry = conn.execute(
            "select content, status, reviewer from knowledge_entry where ontology_id = ?", (imported,)
        ).fetchone()
        assert (entry["content"], entry["status"], entry["reviewer"]) == ("金额需审批。", "confirmed", "expert")


def test_version_one_core_bundle_remains_importable(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    for section in (
        "axioms",
        "eventTypes",
        "aggregates",
        "crossSourceLinks",
        "workflows",
        "permissionPolicies",
        "knowledgeDocuments",
    ):
        bundle.pop(section)
    for section in (
        "axioms",
        "eventTypes",
        "aggregates",
        "crossSourceLinks",
        "workflows",
        "permissionPolicies",
        "knowledgeDocuments",
        "knowledgeEntries",
    ):
        bundle["counts"].pop(section)
    bundle["formatVersion"] = 1
    bundle["scope"] = "core-model"
    result = import_ontology_bundle(
        bundle_fixture["target_platform"],
        bundle,
        version="1.5.0",
        source_bindings=_bindings(bundle, bundle_fixture),
        actor="expert",
    )
    assert result["counts"]["objects"] == 4
    assert result["counts"]["workflows"] == 0


def test_import_is_atomic_when_a_source_binding_or_schema_coordinate_is_wrong(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    before = _counts(bundle_fixture["target_platform"])
    source_key = bundle["sources"][0]["key"]

    with pytest.raises(BundleError, match="来源绑定不完整"):
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings={},
            actor="expert",
        )
    assert _counts(bundle_fixture["target_platform"]) == before

    missing_table = copy.deepcopy(bundle)
    missing_table["sources"][0]["tables"].append("missing_table")
    with pytest.raises(BundleError, match="找不到表 missing_table") as caught:
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            missing_table,
            version="2.0.0",
            source_bindings={source_key: bundle_fixture["target_data_source_id"]},
            actor="expert",
        )
    assert caught.value.status == 409
    assert _counts(bundle_fixture["target_platform"]) == before

    missing_column = copy.deepcopy(bundle)
    missing_column["attributes"][0]["source"]["column"] = "missing_column"
    with pytest.raises(BundleError, match="找不到字段 missing_column") as caught:
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            missing_column,
            version="2.0.0",
            source_bindings={source_key: bundle_fixture["target_data_source_id"]},
            actor="expert",
        )
    assert caught.value.status == 409
    assert _counts(bundle_fixture["target_platform"]) == before


def test_a_relation_survives_a_target_without_the_declared_foreign_key_metadata(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    relation_with_fk = next(item for item in bundle["relations"] if item["sourceForeignKey"])
    column = relation_with_fk["sourceForeignKey"]["column"]
    with connect(bundle_fixture["target_platform"]) as conn:
        conn.execute("delete from source_foreign_key where column_name = ?", (column,))
    result = import_ontology_bundle(
        bundle_fixture["target_platform"],
        bundle,
        version="2.0.0",
        source_bindings=_bindings(bundle, bundle_fixture),
        actor="expert",
    )
    assert any("未声明外键" in warning for warning in result["warnings"])
    with connect(bundle_fixture["target_platform"]) as conn:
        relations = conn.execute(
            "select source_foreign_key_id from business_relation where ontology_id = ?",
            (result["ontologyId"],),
        ).fetchall()
    assert len(relations) == 3


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda bundle: bundle.update(format="other"), "格式无效"),
        (lambda bundle: bundle.update(formatVersion=99), "格式无效"),
        (lambda bundle: bundle.update(scope="everything"), "scope"),
        (lambda bundle: bundle.update(objects=[]), "没有业务对象"),
        (
            lambda bundle: bundle["objects"].append(copy.deepcopy(bundle["objects"][0])),
            "业务对象编码重复",
        ),
        (
            lambda bundle: bundle["attributes"].append(copy.deepcopy(bundle["attributes"][0])),
            "属性编码重复",
        ),
        (
            lambda bundle: bundle["rules"].append(copy.deepcopy(bundle["rules"][0])),
            "规则编码重复",
        ),
        (
            lambda bundle: bundle["rules"][0].update(expression="amount >"),
            "表达式不可执行",
        ),
        (
            lambda bundle: bundle["objects"][0].update(parentObjectCode="missing"),
            "parentObjectCode",
        ),
        (
            lambda bundle: bundle["relations"][0].update(cardinality="many"),
            "基数或关系类型",
        ),
        (
            lambda bundle: bundle["mappings"][0].update(confidence=2),
            "置信度",
        ),
    ],
)
def test_malformed_bundles_are_refused_before_any_ontology_is_created(bundle_fixture, mutation, message):
    bundle = _bundle(bundle_fixture)
    mutation(bundle)
    before = _counts(bundle_fixture["target_platform"])
    with pytest.raises(BundleError, match=message):
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings=_bindings(bundle, bundle_fixture),
            actor="expert",
        )
    assert _counts(bundle_fixture["target_platform"]) == before


def test_rule_dependencies_and_overrides_are_checked_before_commit(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    before = _counts(bundle_fixture["target_platform"])
    first, second = bundle["rules"][0]["code"], bundle["rules"][1]["code"]
    bundle["rules"][0]["dependsOn"] = ["missing_rule"]
    with pytest.raises(BundleError, match="不存在或自身"):
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings=_bindings(bundle, bundle_fixture),
            actor="expert",
        )
    assert _counts(bundle_fixture["target_platform"]) == before

    bundle = _bundle(bundle_fixture)
    bundle["rules"][0]["overrides"] = second
    with pytest.raises(BundleError, match=r"不存在或自身|上级链之外"):
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings=_bindings(bundle, bundle_fixture),
            actor="expert",
        )
    assert _counts(bundle_fixture["target_platform"]) == before
    assert first != second


def test_import_refuses_an_existing_name_and_version(bundle_fixture):
    bundle = _bundle(bundle_fixture)
    bindings = _bindings(bundle, bundle_fixture)
    import_ontology_bundle(
        bundle_fixture["target_platform"],
        bundle,
        version="2.0.0",
        source_bindings=bindings,
        actor="expert",
        name="Duplicate",
    )
    before = _counts(bundle_fixture["target_platform"])
    with pytest.raises(BundleError, match="本体版本已存在") as caught:
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings=bindings,
            actor="expert",
            name="Duplicate",
        )
    assert caught.value.status == 409
    assert _counts(bundle_fixture["target_platform"]) == before


def test_bundle_limits_are_enforced(bundle_fixture, monkeypatch):
    import ontology_platform.ontology_bundle as module

    bundle = _bundle(bundle_fixture)
    monkeypatch.setattr(module, "MAX_OBJECTS", 1)
    with pytest.raises(BundleError, match="最多 1 项"):
        import_ontology_bundle(
            bundle_fixture["target_platform"],
            bundle,
            version="2.0.0",
            source_bindings=_bindings(bundle, bundle_fixture),
            actor="expert",
        )


@pytest.fixture
def client(bundle_fixture, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    platform = bundle_fixture["target_platform"]
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform)
    with TestClient(api.app) as result:
        create_user(platform, "expert", PASSWORD, role_code="ontology_engineer")
        create_user(platform, "reader", PASSWORD, role_code="analyst")
        yield result
    database._platform_adapter = None


def _auth(client, username):
    response = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_http_export_and_import_are_authenticated_and_use_the_identity(bundle_fixture, client, prefix):
    bundle = _bundle(bundle_fixture)
    export = client.get(f"{prefix}/ontologies/{bundle_fixture['source_ontology_id']}/bundle")
    assert export.status_code == 401
    reader = _auth(client, "reader")
    expert = _auth(client, "expert")
    export = client.get(f"{prefix}/ontologies/{bundle_fixture['source_ontology_id']}/bundle", headers=reader)
    assert export.status_code == 404

    # The target client has its own platform database, so move the source ontology through a
    # bundle rather than expecting the source id to exist in this instance.
    before = _counts(bundle_fixture["target_platform"])
    forged = client.post(
        f"{prefix}/ontologies/import-bundle",
        headers=expert,
        json={
            "bundle": bundle,
            "version": "2.0.0",
            "sourceBindings": _bindings(bundle, bundle_fixture),
            "actor": "forged",
        },
    )
    assert forged.status_code == 422
    assert _counts(bundle_fixture["target_platform"]) == before

    denied = client.post(
        f"{prefix}/ontologies/import-bundle",
        headers=reader,
        json={
            "bundle": bundle,
            "version": "2.0.0",
            "sourceBindings": _bindings(bundle, bundle_fixture),
        },
    )
    assert denied.status_code == 403
    imported = client.post(
        f"{prefix}/ontologies/import-bundle",
        headers=expert,
        json={
            "bundle": bundle,
            "version": "2.0.0",
            "name": "HTTP imported",
            "domain": "合同管理",
            "sourceBindings": _bindings(bundle, bundle_fixture),
        },
    )
    assert imported.status_code == 201, imported.text
    assert imported.json()["counts"]["mappings"] == bundle["counts"]["mappings"]
    with connect(bundle_fixture["target_platform"]) as conn:
        actor = conn.execute(
            "select actor from audit_log where action = 'import_ontology_bundle' order by id desc limit 1"
        ).fetchone()["actor"]
    assert actor == "expert"


def test_http_download_is_readable_in_the_source_instance(bundle_fixture, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    platform = bundle_fixture["source_platform"]
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", platform)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", platform)
    with TestClient(api.app) as client:
        create_user(platform, "reader", PASSWORD, role_code="analyst")
        headers = _auth(client, "reader")
        response = client.get(f"/ontologies/{bundle_fixture['source_ontology_id']}/bundle", headers=headers)
    database._platform_adapter = None
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-store"
    assert (
        f"ontology-{bundle_fixture['source_ontology_id']}-v0.1.0.model.json" in response.headers["content-disposition"]
    )
    payload = response.json()
    assert payload["format"] == BUNDLE_FORMAT
    assert payload["counts"]["objects"] == 4
    assert "华东能源集团" not in response.text


@pytest.mark.parametrize(
    ("bindings", "status"),
    [
        ({}, 400),
        ({"source-1": 999999}, 404),
        ({"source-1": 2, "extra": 2}, 400),
        ({"source-1": True}, 422),
    ],
)
def test_http_binding_errors_have_stable_codes_and_do_not_create_drafts(bundle_fixture, client, bindings, status):
    bundle = _bundle(bundle_fixture)
    expert = _auth(client, "expert")
    before = _counts(bundle_fixture["target_platform"])
    response = client.post(
        "/ontologies/import-bundle",
        headers=expert,
        json={
            "bundle": bundle,
            "version": "2.0.0",
            "sourceBindings": bindings,
        },
    )
    assert response.status_code == status
    if status in (400, 404):
        assert response.json()["code"] == (
            "bundle_source_binding_incomplete" if status == 400 else "data_source_not_found"
        )
    assert _counts(bundle_fixture["target_platform"]) == before


def test_cli_exports_and_imports_the_same_bundle_without_a_server(bundle_fixture, tmp_path, capsys):
    target = tmp_path / "contracts.model.json"
    exit_code = main(
        [
            "--platform-db",
            str(bundle_fixture["source_platform"]),
            "bundle-export",
            str(bundle_fixture["source_ontology_id"]),
            "--output",
            str(target),
        ]
    )
    capsys.readouterr()
    assert exit_code == 0
    exported = json.loads(target.read_text(encoding="utf-8"))
    assert exported["format"] == BUNDLE_FORMAT
    assert exported["counts"]["objects"] == 4

    source_key = exported["sources"][0]["key"]
    exit_code = main(
        [
            "--platform-db",
            str(bundle_fixture["target_platform"]),
            "bundle-import",
            str(target),
            "--version",
            "3.0.0",
            "--name",
            "CLI imported",
            "--domain",
            "合同管理",
            "--bind",
            f"{source_key}={bundle_fixture['target_data_source_id']}",
            "--actor",
            "cli-expert",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0, captured.err
    result = json.loads(captured.out)
    assert result["name"] == "CLI imported"
    assert result["version"] == "3.0.0"
    assert result["status"] == "draft"
    assert result["counts"]["mappings"] == exported["counts"]["mappings"]
    with connect(bundle_fixture["target_platform"]) as conn:
        actor = conn.execute("select actor from audit_log where action = 'import_ontology_bundle'").fetchone()["actor"]
        statuses = {
            row["status"]
            for row in conn.execute(
                "select status from semantic_mapping where ontology_id = ?", (result["ontologyId"],)
            )
        }
    assert actor == "cli-expert"
    assert statuses == {"pending"}


def test_cli_bundle_errors_are_actionable_and_bilingual(bundle_fixture, tmp_path, capsys, monkeypatch):
    bundle = _bundle(bundle_fixture)
    target = tmp_path / "contracts.model.json"
    target.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    source_key = bundle["sources"][0]["key"]

    exit_code = main(
        [
            "--platform-db",
            str(bundle_fixture["target_platform"]),
            "bundle-import",
            str(target),
            "--version",
            "3.0.0",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "来源绑定不完整" in captured.err

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("ONTOLOGY_LANG", "en")
    exit_code = main(
        [
            "--platform-db",
            str(bundle_fixture["target_platform"]),
            "bundle-import",
            str(malformed),
            "--version",
            "3.0.0",
            "--bind",
            f"{source_key}={bundle_fixture['target_data_source_id']}",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "not valid JSON" in captured.err
    assert "Traceback" not in captured.err

    with pytest.raises(SystemExit) as caught:
        main(
            [
                "--platform-db",
                str(bundle_fixture["target_platform"]),
                "bundle-import",
                str(target),
                "--version",
                "3.0.0",
                "--bind",
                "source-without-id",
            ]
        )
    assert caught.value.code == 2
    assert "SOURCE_KEY=DATA_SOURCE_ID" in capsys.readouterr().err

    exit_code = main(
        [
            "--platform-db",
            str(bundle_fixture["target_platform"]),
            "bundle-import",
            str(target),
            "--version",
            "3.0.0",
            "--bind",
            f"{source_key}={bundle_fixture['target_data_source_id']}",
            "--bind",
            f"{source_key}={bundle_fixture['target_data_source_id']}",
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "can be bound only once" in captured.err

    with pytest.raises(SystemExit) as caught:
        main(["--lang", "en", "--help"])
    assert caught.value.code == 0
    assert "portable full-model bundle" in capsys.readouterr().out
