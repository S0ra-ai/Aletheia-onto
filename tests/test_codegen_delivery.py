"""Downloaded SDKs must compile and consume real authenticated ASGI responses."""

from __future__ import annotations

import importlib
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from ontology_platform.auth import create_user
from ontology_platform.codegen import CodegenError, generate_typescript
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.governance import bulk_review_semantic_mappings, publish_ontology, upsert_business_rule
from ontology_platform.metadata import register_data_source, scan_data_source
from ontology_platform.ontology import generate_ontology_draft

ROOT = Path(__file__).resolve().parents[1]
TSC = ROOT / "frontend/node_modules/.bin/tsc"
PASSWORD = "sdk-delivery-test-password"


@pytest.fixture
def model(tmp_path):
    db = tmp_path / "platform.sqlite3"
    source = tmp_path / "business.sqlite3"
    with sqlite3.connect(source) as conn:
        conn.executescript(
            "create table orders(id integer primary key, amount numeric not null, memo text);"
            "insert into orders values(1, 200, 'ready'), (2, 50, 'review'), (3, -1, 'blocked');"
        )
    initialize_platform_db(db)
    registered = register_data_source(db, "Business", "sqlite", str(source), domain="sdk")
    scan_data_source(db, registered.id)
    oid = generate_ontology_draft(db, registered.id, name="SDK model")["id"]
    with connect(db) as conn:
        code = conn.execute("select code from business_object where ontology_id = ?", (oid,)).fetchone()["code"]
    for rule, expression, severity in [
        ("positive", "amount > 0", "blocking"),
        ("threshold", "amount >= 100", "warning"),
    ]:
        upsert_business_rule(db, oid, rule, rule, "validation", code, expression, severity, rule, "tester")
    bulk_review_semantic_mappings(db, oid, "confirmed", "expert")
    publish_ontology(db, oid, "tester")
    return db, oid, code, source


@pytest.fixture
def client(model, monkeypatch):
    import ontology_platform.api as api
    import ontology_platform.database as database

    db, _, _, _ = model
    monkeypatch.delenv("ONTOLOGY_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("ONTOLOGY_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ONTOLOGY_ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(database, "_platform_adapter", None)
    monkeypatch.setattr(database, "DEFAULT_PLATFORM_DB", db)
    api = importlib.reload(api)
    monkeypatch.setattr(api, "DEFAULT_PLATFORM_DB", db)
    with TestClient(api.app) as result:
        create_user(db, "reader", PASSWORD, role_code="analyst")
        yield result
    database._platform_adapter = None


def auth(client, username="reader"):
    response = client.post("/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def compile_sdk(directory, content, extra=""):
    target = directory / "ontology.ts"
    target.write_text(content)
    inputs = [target]
    if extra:
        consumer = directory / "consumer.ts"
        consumer.write_text(extra)
        inputs.append(consumer)
    result = subprocess.run(
        [
            str(TSC),
            "--ignoreConfig",
            "--strict",
            "--erasableSyntaxOnly",
            "--target",
            "ES2022",
            "--module",
            "commonjs",
            "--lib",
            "ES2022,DOM",
            "--outDir",
            str(directory / "compiled"),
            *(str(path) for path in inputs),
        ],
        cwd=ROOT / "frontend",
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return directory / "compiled"


@pytest.mark.parametrize("prefix", ["", "/v1", "/api"])
def test_download_is_authenticated_read_only_and_matches_the_cli_generator(model, client, prefix):
    db, oid, _, source = model
    path = f"{prefix}/ontologies/{oid}/codegen/typescript"
    assert client.get(path).status_code == 401
    headers = auth(client)
    with connect(db) as conn:
        before = [dict(row) for row in conn.execute("select * from audit_log order by id")]
    # Source availability is irrelevant: code generation reads declarations only.
    source.unlink()
    response = client.get(path, headers=headers)
    assert response.status_code == 200, response.text
    assert response.text == generate_typescript(db, oid)
    assert response.headers["content-type"].startswith("application/typescript")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"] == f'attachment; filename="ontology-{oid}.ts"'
    assert str(db) not in response.text
    assert str(source) not in response.text
    assert "sdk-delivery-test-password" not in response.text
    with connect(db) as conn:
        assert [dict(row) for row in conn.execute("select * from audit_log order by id")] == before


@pytest.mark.parametrize("status", ["draft", "reviewing", "deprecated"])
def test_http_refuses_unpublished_versions_even_with_a_draft_override_query(model, client, status):
    db, oid, _, _ = model
    with connect(db) as conn:
        conn.execute("update ontology set status = ? where id = ?", (status, oid))
    response = client.get(
        f"/ontologies/{oid}/codegen/typescript?allow_draft=true&allowDraft=true", headers=auth(client)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "codegen_requires_published"
    assert "content-disposition" not in response.headers


def test_http_missing_version_and_ungeneratable_models_have_actionable_errors(model, client):
    db, oid, _, _ = model
    headers = auth(client)
    missing = client.get("/ontologies/999999/codegen/typescript", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "ontology_not_found"
    with connect(db) as conn:
        conn.execute("update business_object set code = '合同' where ontology_id = ?", (oid,))
    invalid = client.get(f"/ontologies/{oid}/codegen/typescript", headers=headers)
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "codegen_identifier_invalid"


@pytest.mark.parametrize(
    ("codes", "names"),
    [
        (["123_order"], ["Model123Order"]),
        (
            ["assessment", "transport", "record", "object", "object_code"],
            ["ModelAssessment", "ModelTransport", "ModelRecord", "ModelObject", "ModelObjectCode"],
        ),
    ],
)
@pytest.mark.skipif(not TSC.exists(), reason="需要 frontend 的 TypeScript 编译器")
def test_digit_and_sdk_reserved_object_names_generate_compilable_types(model, tmp_path, codes, names):
    db, oid, _, _ = model
    with connect(db) as conn:
        conn.executemany(
            "insert into business_object(ontology_id, code, name, description) values(?, ?, 'Extra', '')",
            [(oid, code) for code in codes],
        )
    content = generate_typescript(db, oid)
    for name in names:
        assert f"export interface {name} {{" in content
    compile_sdk(tmp_path, content)


@pytest.mark.parametrize(
    "codes", [["order-item", "order_item"], ["assessment", "model_assessment"], ["foo", "foo_rule_code"]]
)
def test_interface_and_rule_alias_collisions_are_refused_instead_of_silently_merging(model, codes):
    db, oid, _, _ = model
    with connect(db) as conn:
        conn.executemany(
            "insert into business_object(ontology_id, code, name, description) values(?, ?, 'Extra', '')",
            [(oid, code) for code in codes],
        )
    with pytest.raises(CodegenError, match="类型名冲突"):
        generate_typescript(db, oid)


def test_attribute_relation_name_collision_is_refused(model):
    db, oid, _, _ = model
    with connect(db) as conn:
        obj = conn.execute("select id from business_object where ontology_id = ?", (oid,)).fetchone()["id"]
        conn.execute(
            "insert into business_relation(ontology_id, code, name, source_object_id, target_object_id, relation_type)"
            " values(?, 'amount', 'Amount relation', ?, ?, 'association')",
            (oid, obj, obj),
        )
    with pytest.raises(CodegenError, match="字段名冲突"):
        generate_typescript(db, oid)


@pytest.mark.skipif(not TSC.exists(), reason="需要 frontend 的 TypeScript 编译器")
def test_business_text_is_escaped_and_inactive_rules_are_not_called_published(model, tmp_path):
    db, oid, _, _ = model
    with connect(db) as conn:
        conn.execute(
            "update business_object set name = ?, description = ? where ontology_id = ?",
            ("Name */\nmalformed", 'desc */ export const broken = "unterminated', oid),
        )
        conn.execute("update ontology set name = ? where id = ?", ("Model\nexport invalid", oid))
        conn.execute(
            "insert into business_attribute(object_id, code, name, data_type, required)"
            " select id, ?, ?, 'string', 0 from business_object where ontology_id = ?",
            ('quoted"\\field\n', "Unsafe */ name", oid),
        )
        conn.execute(
            "update business_rule set code = ?, natural_language = ? where ontology_id = ? and code = 'positive'",
            ('rule"\\code', "Description", oid),
        )
        conn.execute(
            "update business_rule set status = 'disabled' where ontology_id = ? and code = 'threshold'", (oid,)
        )
    content = generate_typescript(db, oid)
    assert '"threshold"' not in content
    assert json.dumps('rule"\\code', ensure_ascii=False) in content
    compile_sdk(tmp_path, content)


@pytest.mark.skipif(not TSC.exists() or shutil.which("node") is None, reason="需要 TypeScript 与 Node")
def test_compiled_sdk_consumes_actual_asgi_assessments_explanations_and_events(model, client, tmp_path):
    """A pipe bridges generated fetch calls to TestClient; no server or network listener."""
    _, oid, code, _ = model
    headers = auth(client)
    download = client.get(f"/ontologies/{oid}/codegen/typescript", headers=headers)
    assert download.status_code == 200
    compile_sdk(
        tmp_path,
        download.text,
        """
import type { Assessment, EventHistory, InstanceExplanation, OntologyClient, ObjectCode } from "./ontology";
export async function inspect(client: OntologyClient, object: ObjectCode, id: string) {
  const result: Assessment = await client.assess(object, id);
  const status: "approved" | "review" | "blocked" = result.decision.status;
  const names: string[] = result.ruleResults.map(rule => rule.ruleName);
  const rules: string[] = result.ruleResults.map(rule => rule.ruleCode);
  const severity: ("blocking" | "warning" | "info")[] = result.ruleResults.map(rule => rule.severity);
  return { status, names, rules, severity, kernel: result.semanticKernel, id: result.decision.decisionId };
}
export async function inspectRelated(client: OntologyClient, object: ObjectCode, id: string) {
  const explanation: InstanceExplanation = await client.explain(object, id);
  const timeline: EventHistory = await client.timeline(object, id);
  const attribute: string = explanation.attributes[0]?.attributeCode ?? "";
  const aggregate: number = explanation.aggregates[0]?.rowCount ?? 0;
  const event: string = timeline.items[0]?.eventCode ?? "";
  return {
    attribute, aggregate, event,
    object: explanation.objectCode,
    complete: !timeline.truncated,
    explanation: explanation.explanation,
  };
}
""",
    )
    runner = tmp_path / "run.cjs"
    runner.write_text("""
const assert = require("node:assert/strict");
const readline = require("node:readline");
const { OntologyClient, FetchTransport, OntologyApiError } = require("./compiled/ontology.js");
const { inspect, inspectRelated } = require("./compiled/consumer.js");
const input = readline.createInterface({ input: process.stdin });
const inbox = input[Symbol.asyncIterator]();
global.fetch = async (url, options) => {
  process.stdout.write(JSON.stringify({ url, options }) + "\\n");
  const { value } = await inbox.next();
  const response = JSON.parse(value);
  return new Response(response.body, { status: response.status, headers: response.headers });
};
(async () => {
  try {
    const code = process.argv[2];
    let token = process.env.SDK_TEST_TOKEN;
    const sdk = new OntologyClient(new FetchTransport("", () => token));
    for (const [id, expected] of [["1", "approved"], ["2", "review"], ["3", "blocked"]]) {
      const value = await inspect(sdk, code, id);
      assert.equal(value.status, expected);
      assert.equal(value.kernel.instanceId, id);
      assert.ok(value.rules.includes("positive"));
      assert.ok(value.names.every(name => typeof name === "string"));
      assert.ok(value.severity.includes("blocking"));
      assert.equal(typeof value.id, "string");
    }
    const related = await inspectRelated(sdk, code, "1");
    assert.equal(typeof related.attribute, "string");
    assert.equal(related.aggregate, 0);
    assert.equal(typeof related.event, "string");
    assert.equal(related.object, code);
    assert.equal(related.complete, true);
    assert.ok(related.explanation.length > 0);
    const past = "2026-01-01T00:00:00Z";
    await assert.rejects(() => sdk.assess(code, "1", past), error => error.status === 400);
    await assert.rejects(() => sdk.explain(code, "1", past), error => error.status === 404);
    await assert.rejects(() => sdk.assess(code, "999"), error => error instanceof OntologyApiError && error.status === 404);
    token = "";
    await assert.rejects(() => sdk.assess(code, "1"), error => error instanceof OntologyApiError && error.status === 401);
    process.stdout.write(JSON.stringify({ done: true }) + "\\n");
  } finally {
    input.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
""")
    import os

    env = {**os.environ, "SDK_TEST_TOKEN": headers["Authorization"].removeprefix("Bearer ")}
    process = subprocess.Popen(
        ["node", str(runner), code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    requests = []
    try:
        assert process.stdin and process.stdout
        for line in process.stdout:
            request = json.loads(line)
            if request.get("done"):
                break
            requests.append(request)
            options = request["options"]
            response = client.request(
                options["method"], request["url"], headers=options["headers"], content=options.get("body")
            )
            process.stdin.write(
                json.dumps(
                    {
                        "status": response.status_code,
                        "body": response.text,
                        "headers": {"Content-Type": response.headers["content-type"]},
                    }
                )
                + "\n"
            )
            process.stdin.flush()
        _, stderr = process.communicate(timeout=15)
        assert process.returncode == 0, stderr
        assert len(requests) == 9
        assert requests[-1]["options"]["credentials"] == "omit"
        assert "Authorization" not in requests[-1]["options"]["headers"]
        assert "asOf=2026-01-01T00%3A00%3A00Z" in requests[5]["url"]
        assert "asOf=2026-01-01T00%3A00%3A00Z" in requests[6]["url"]
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
