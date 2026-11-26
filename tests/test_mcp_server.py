"""The MCP server is the agent-facing form of the same modelling workflow."""

from __future__ import annotations

import io
import json

import pytest
from ontology_platform.bootstrap import prepare_database
from ontology_platform.database import connect, initialize_platform_db
from ontology_platform.demo import run_contract_demo
from ontology_platform.mcp_server import MCPServer, serve
from ontology_platform.workflow_permission import seed_default_roles_and_policies


@pytest.fixture
def platform(tmp_path):
    path = tmp_path / "platform.sqlite3"
    initialize_platform_db(path)
    with connect(path) as conn:
        prepare_database(conn)
    result = run_contract_demo(path, tmp_path / "contracts.sqlite3")
    seed_default_roles_and_policies(path)
    return {"path": path, "ontology_id": result["ontologyId"], "object_code": result["objectCode"]}


def _rpc(server: MCPServer, method: str, params=None, request_id=1):
    response = server.dispatch({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}})
    assert response is not None
    return response


def _call(server: MCPServer, name: str, arguments: dict, request_id=1):
    response = _rpc(server, "tools/call", {"name": name, "arguments": arguments}, request_id)
    result = response["result"]
    text = result["content"][0]["text"]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = text
    return result, payload


def test_initialize_and_tools_list_describe_the_modeling_workflow(platform):
    server = MCPServer(platform["path"], actor="agent")
    initialized = _rpc(server, "initialize")
    assert initialized["result"]["protocolVersion"]
    assert initialized["result"]["capabilities"]["tools"]["listChanged"] is False
    listed = _rpc(server, "tools/list")["result"]["tools"]
    names = {tool["name"] for tool in listed}
    assert {
        "scan_data_source",
        "generate_ontology_draft",
        "save_model_element",
        "auto_match_object_mappings",
        "create_metric",
        "review_semantic_mappings",
        "publish_ontology",
    } <= names
    assert all(tool["inputSchema"]["type"] == "object" for tool in listed)


def test_agent_can_read_the_ontology_define_a_metric_and_audit_the_actor(platform):
    server = MCPServer(platform["path"], actor="agent-modeller")
    ontology_id = platform["ontology_id"]
    _, detail = _call(server, "get_ontology", {"ontologyId": ontology_id})
    assert detail["ontology"]["status"] == "draft"
    assert detail["objects"]
    attribute = next(item for item in detail["attributes"] if item["dataType"] == "number")

    _, metric = _call(
        server,
        "create_metric",
        {
            "ontologyId": ontology_id,
            "code": "AgentAmount",
            "name": "Agent amount",
            "objectCode": attribute["objectCode"],
            "aggregation": "sum",
            "measureAttributeCode": attribute["code"],
            "filterExpression": f"{attribute['code']} > 0",
        },
    )
    assert metric["formula"].startswith("SUM(")
    _, certified = _call(
        server,
        "certify_metric",
        {"ontologyId": ontology_id, "metricId": metric["id"], "note": "Reviewed by the agent operator"},
    )
    assert certified["status"] == "certified"
    from ontology_platform.database import connect

    with connect(platform["path"]) as conn:
        actors = [
            row["actor"]
            for row in conn.execute(
                "select actor from audit_log where action in ('create_metric', 'certify_metric') order by id"
            )
        ]
    assert actors == ["agent-modeller", "agent-modeller"]


def test_agent_can_adjust_a_draft_object_through_the_model_editor(platform):
    server = MCPServer(platform["path"], actor="agent-modeller")
    _, detail = _call(server, "get_ontology", {"ontologyId": platform["ontology_id"]})
    target = detail["objects"][0]
    result, updated = _call(
        server,
        "save_model_element",
        {
            "ontologyId": platform["ontology_id"],
            "kind": "objects",
            "elementId": target["id"],
            "values": {
                "code": target["code"],
                "name": target["name"],
                "sourceTableId": target["sourceTableId"],
                "description": "Agent verified the inferred object against the source table.",
            },
        },
    )
    assert not result["isError"]
    assert updated["objects"]
    _, refreshed = _call(server, "get_ontology", {"ontologyId": platform["ontology_id"]})
    changed = next(item for item in refreshed["objects"] if item["id"] == target["id"])
    assert changed["description"].startswith("Agent verified")
    from ontology_platform.database import connect

    with connect(platform["path"]) as conn:
        audit = conn.execute(
            "select actor, action from audit_log where action = 'save_model_element' order by id desc limit 1"
        ).fetchone()
    assert (audit["actor"], audit["action"]) == ("agent-modeller", "save_model_element")


def test_agent_can_ask_a_grounded_question_and_save_the_view(platform):
    server = MCPServer(platform["path"], actor="analyst", role_code="admin")
    ontology_id = platform["ontology_id"]
    _call(
        server,
        "create_metric",
        {
            "ontologyId": ontology_id,
            "code": "ContractCount",
            "name": "合同总数",
            "objectCode": platform["object_code"],
            "aggregation": "count",
        },
    )
    result, answered = _call(
        server,
        "run_analytics_query",
        {"ontologyId": ontology_id, "question": "合同总数", "metricCode": "ContractCount"},
    )
    assert not result["isError"], answered
    assert answered["plan"]["sql"]
    assert answered["rows"][0]["value"] == 3
    _, saved = _call(
        server,
        "save_analytics_bookmark",
        {
            "ontologyId": ontology_id,
            "name": "合同总数看板",
            "question": "合同总数",
            "metricCode": "ContractCount",
            "chartType": "kpi",
        },
    )
    assert saved["queryPlan"]["sql"]
    _, listed = _call(server, "list_analytics_bookmarks", {"ontologyId": ontology_id})
    assert listed["items"][0]["name"] == "合同总数看板"


def test_mapping_bulk_review_requires_an_explicit_scope(platform):
    server = MCPServer(platform["path"], actor="agent")
    result, payload = _call(
        server,
        "review_semantic_mappings",
        {"ontologyId": platform["ontology_id"], "status": "confirmed"},
    )
    assert result["isError"] is True
    assert isinstance(payload, str)
    assert "confirmAll=true" in payload


def test_agent_can_inspect_operation_bindings_and_preflight_without_executing(platform):
    server = MCPServer(platform["path"], actor="agent")
    _, created = _call(
        server,
        "create_operation_type",
        {
            "ontologyId": platform["ontology_id"],
            "code": "submit_for_approval",
            "name": "提交合同审批",
            "objectCode": platform["object_code"],
            "operationType": "transition",
            "inputAttributes": ["amount"],
            "preconditionExpression": "amount > 0",
        },
    )
    _, bindings = _call(
        server,
        "list_operation_bindings",
        {"ontologyId": platform["ontology_id"]},
    )
    item = next(row for row in bindings["items"] if row["id"] == created["id"])
    assert item["binding"]["status"] == "ready"
    assert item["binding"]["api"]["method"] == "POST"

    result, preflight = _call(
        server,
        "preflight_operation",
        {
            "ontologyId": platform["ontology_id"],
            "operationId": created["id"],
            "values": {"amount": 10},
        },
    )
    assert not result["isError"]
    assert preflight["executable"] is True
    assert preflight["preconditionSatisfied"] is True


def test_mapping_review_and_publish_confirm_guard(platform):
    server = MCPServer(platform["path"], actor="agent")
    _, queue = _call(server, "list_semantic_mappings", {"ontologyId": platform["ontology_id"]})
    mapping = queue["items"][0]
    _, reviewed = _call(
        server,
        "review_semantic_mapping",
        {"mappingId": mapping["id"], "status": "confirmed", "note": "Verified by agent"},
    )
    assert reviewed["id"] == mapping["id"]

    result, payload = _call(server, "publish_ontology", {"ontologyId": platform["ontology_id"]})
    assert result["isError"] is True
    assert isinstance(payload, str)
    assert "confirm=true" in payload


def test_stdio_transport_emits_only_protocol_frames(platform):
    requests = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "list_ontologies", "arguments": {}},
                }
            ),
            "not-json",
        ]
    )
    output = io.StringIO()
    assert serve(platform["path"], actor="stdio-agent", stdin=io.StringIO(requests), stdout=output) == 0
    lines = [json.loads(line) for line in output.getvalue().splitlines() if line.strip()]
    assert [line.get("id") for line in lines] == [1, 2, None]
    assert lines[0]["result"]["serverInfo"]["name"] == "aletheia-ontology"
    assert lines[2]["error"]["code"] == -32700
