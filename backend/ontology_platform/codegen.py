"""Code generation from a published ontology: types and a client that cannot drift.

ROADMAP stage F's last item. The frontend maintains 1143 hand-written lines mirroring the
backend, and `docs/architecture-debt.md` records why that is debt: not the duplication, but
that **the two copies can disagree with nothing failing**. That is not hypothetical -- the
model configuration endpoint silently discarded four fields the frontend had always sent.

Generating the *platform's* own types from OpenAPI remains blocked, and for a reason worth
stating precisely: every endpoint returns `dict[str, object]`, so no response schema exists
to generate from. Annotating 144 response models would freeze the response shapes into the
API layer, which is a larger commitment than the debt justifies.

What *is* generatable, and more valuable, is the layer nobody could hand-write correctly:
**the types of a user's own business objects.** `contract.amount` is a decimal with a unit,
`contract.customer_id` points at a customer, `signature.status` is one of four declared
states -- all of that is already in the ontology, and none of it is in any TypeScript file
today. A developer building a form over `contract` reads the database schema and guesses.

So this generates from the ontology rather than from the API:

- one interface per business object, with declared types, units and optionality
- relation fields typed as the object they point at, not as `number`
- a typed client for the endpoints whose shape *is* known: assess, explain, events
- a stable header naming the ontology and version the output came from

## Regenerating is the point, so output is overwritten

The opposite decision from `scaffold.py`, and deliberately. A scaffold is a starting point
the user then owns; generated types are a *projection* of the ontology and must be
regenerated whenever it changes. Refusing to overwrite would mean a stale projection is the
default, which defeats the purpose.

The generated file therefore says, in its first line, that it is generated and must not be
edited -- and includes the ontology version, so a reviewer seeing a conflict knows whether
they are looking at a regeneration or at someone's edit.

## Only published ontologies

A draft's objects and attributes change while someone is still reviewing mappings.
Generating from one produces types that describe a model nobody has agreed to, and the
first sign of trouble is a compile error in code that was correct yesterday. Publishing is
the point at which the shape is a commitment (ADR-0002's release gate), so that is the
point at which it can be projected.

Stability: experimental (ADR-0007). Generated files are outputs, never sources.
"""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path
from typing import Any

from .context import PlatformDb
from .database import connect
from .ontology import summarize_ontology
from .schema import dialect_of

__all__ = [
    "TS_BY_DATA_TYPE",
    "CodegenError",
    "generate_typescript",
    "write_typescript",
]

# Platform data types to TypeScript. `string` is the fallback rather than an error: an
# unmapped type must still produce a field, because a missing field is a field the developer
# does not know exists, while a string-typed one is merely imprecise.
#
# `decimal`/`numeric` map to `number` and not to a decimal library. That loses precision in
# JavaScript, and the honest place to say so is the generated comment on the field -- a
# generator that silently emitted `string` for money would break every arithmetic the
# developer writes.
TS_BY_DATA_TYPE = {
    "string": "string",
    "text": "string",
    "integer": "number",
    "int": "number",
    "number": "number",
    "numeric": "number",
    "decimal": "number",
    "float": "number",
    "double": "number",
    "boolean": "boolean",
    "bool": "boolean",
    "date": "string",
    "datetime": "string",
    "timestamp": "string",
    "json": "unknown",
}

# Types where the JSON representation differs from the name, and a developer will otherwise
# assume wrong. Emitted as a trailing comment on the field.
_TYPE_NOTES = {
    "date": "ISO 日期字符串，如 2026-08-01",
    "datetime": "ISO 时间戳字符串",
    "timestamp": "ISO 时间戳字符串",
    # `number` is what the scanner normalises numeric/decimal columns to, so the note has to
    # hang off that name -- attaching it only to `decimal` would mean it never appeared.
    "number": "JavaScript number 精度有限，金额比较请在服务端做",
    "decimal": "JavaScript number 精度有限，金额比较请在服务端做",
    "numeric": "JavaScript number 精度有限，金额比较请在服务端做",
    "json": "结构由业务系统决定，平台不解释",
}


class CodegenError(ValueError):
    """Raised when an ontology cannot be projected into code."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _identifier(code: str) -> str:
    """A code as a TypeScript interface name.

    Separators become word boundaries. Codes without ASCII letters or digits are
    refused; collisions are checked across the whole generated module.
    """
    parts = [part for part in re.split(r"[^0-9a-zA-Z]+", code) if part]
    if not parts:
        raise CodegenError(f"业务对象编码 {code!r} 不含可用于类型名的字符，请改为 ASCII 编码")
    name = "".join(part[:1].upper() + part[1:] for part in parts)
    return f"Model{name}" if name[0].isdigit() or name in _CLIENT_NAMES else name


_CLIENT_NAMES = {
    "ObjectCode",
    "Decision",
    "RuleResult",
    "Assessment",
    "Transport",
    "OntologyClient",
    "FetchTransport",
    "OntologyApiError",
    "Record",
    "Promise",
    "Error",
    "URLSearchParams",
    "String",
    "JSON",
    "Array",
    "Blob",
    "Boolean",
    "Date",
    "Function",
    "Headers",
    "Map",
    "Number",
    "Object",
    "Request",
    "Response",
    "Set",
    "URL",
    "Partial",
    "Readonly",
    "Pick",
    "Omit",
    "Required",
    "Exclude",
    "Extract",
    "ExplainedAttribute",
    "ExplainedAggregate",
    "TimelineEntry",
    "InstanceExplanation",
    "TimelineEvent",
    "EventHistory",
    "MetricCode",
    "MetricDefinition",
    "OperationCode",
    "OperationDefinition",
}


def _type_names(objects: list[dict[str, Any]]) -> dict[str, str]:
    names: dict[str, str] = {}
    used: set[str] = set(_CLIENT_NAMES)
    for item in objects:
        code = item["code"]
        name = _identifier(code)
        if name in used or f"{name}RuleCode" in used:
            raise CodegenError(f"生成类型名冲突: {code} -> {name}。请调整业务对象编码。")
        names[code] = name
        used.update((name, f"{name}RuleCode"))
    return names


def _literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _value_type_names(
    value_types: list[dict[str, Any]],
    object_names: dict[str, str],
) -> dict[str, str]:
    used: set[str] = set(_CLIENT_NAMES)
    used.update(object_names.values())
    used.update(f"{name}RuleCode" for name in object_names.values())
    names: dict[str, str] = {}
    for item in value_types:
        base = _identifier(item["code"])
        name = base
        if name in used:
            name = f"ValueType{base}"
        if name in used:
            raise CodegenError(f"生成值类型名冲突: {item['code']} -> {name}。请调整值类型编码。")
        names[item["code"]] = name
        used.add(name)
    return names


def _comment(value: str) -> str:
    """Keep business text inside one comment even when it contains a terminator."""
    return " ".join(value.splitlines()).replace("*/", "* /")


def _field_name(code: str) -> str:
    """An attribute code as an object key.

    Quoted when it is not a valid identifier rather than rewritten: renaming would break the
    correspondence with the API's actual key, and a form binding to the renamed field would
    read undefined.
    """
    return code if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", code) else _literal(code)


def generate_typescript(platform_db: PlatformDb, ontology_id: int, *, allow_draft: bool = False) -> str:
    """Project one ontology into TypeScript declarations plus a typed client.

    `allow_draft` exists for local iteration and defaults to off. A draft's shape changes
    while mappings are still under review, so generating from one produces types describing a
    model nobody has agreed to -- and the first symptom is a compile error in code that was
    correct yesterday.
    """
    with connect(platform_db) as conn:
        conn.execute(
            {
                "sqlite": "begin",
                "postgresql": "set transaction isolation level repeatable read, read only",
                "mysql": "start transaction with consistent snapshot, read only",
            }[dialect_of(conn)]
        )
        detail = summarize_ontology(conn, ontology_id)

    ontology = detail["ontology"]
    if ontology["status"] != "published" and not allow_draft:
        raise CodegenError(
            f"本体 {ontology_id} 当前为 {ontology['status']}，仅已发布本体可生成代码。"
            "草案的对象与属性会在映射审核期间变动，据此生成的类型描述的是没人同意过的模型。"
            "本地迭代可传 allow_draft=True。",
            status=409,
        )

    objects = detail["objects"]
    if not objects:
        raise CodegenError(f"本体 {ontology_id} 没有业务对象，无可生成内容")
    names = _type_names(objects)

    attributes_by_object: dict[str, list[dict[str, Any]]] = {}
    for item in detail["attributes"]:
        attributes_by_object.setdefault(item["objectCode"], []).append(item)
    value_types = {item["code"]: item for item in detail.get("valueTypes", [])}
    value_type_names = _value_type_names(list(value_types.values()), names)

    relations_by_source: dict[str, list[dict[str, Any]]] = {}
    for item in detail["relations"]:
        relations_by_source.setdefault(item["sourceCode"], []).append(item)

    rules_by_object: dict[str, list[dict[str, Any]]] = {}
    for item in detail["rules"]:
        if item["status"] == "published":
            rules_by_object.setdefault(item["scopeObjectCode"], []).append(item)

    lines = [
        "// 由 Aletheia 从本体生成，请勿手工编辑。",
        f"// 本体: {_comment(ontology['name'])}  版本: {_comment(ontology['version'])}  域: {_comment(ontology['domain'])}",
        f"// ID: {ontology['id']}  状态: {_comment(ontology['status'])}",
        "//",
        "// 重新生成: aletheia codegen <ontologyId> --output <path>",
        "// 本体变更后必须重新生成——手工修改会在下一次生成时丢失，",
        "// 而「手工改过的生成文件」与「已过期的生成文件」在评审时无从区分。",
        "",
    ]

    used_value_types: list[dict[str, Any]] = []
    used_codes: set[str] = set()
    for attribute in detail["attributes"]:
        code = attribute.get("valueTypeCode") or ""
        if code and code in value_types and code not in used_codes:
            used_codes.add(code)
            used_value_types.append(value_types[code])
    for value_type in sorted(used_value_types, key=lambda item: item["code"]):
        if not value_type.get("enumValues"):
            continue
        alias = value_type_names[value_type["code"]]
        union = " | ".join(_literal(value) for value in value_type["enumValues"])
        lines.append(f"/** {_comment(value_type['name'])}（值类型 {value_type['code']} 的闭集取值） */")
        lines.append(f"export type {alias} = {union};")
        lines.append("")

    operation_types = detail.get("operationTypes", [])
    if operation_types:
        operation_codes = " | ".join(
            _literal(item["code"]) for item in sorted(operation_types, key=lambda item: item["code"])
        )
        lines.append("/** 本体声明的业务操作。 */")
        lines.append(f"export type OperationCode = {operation_codes};")
        lines.append("")
        lines.append("export interface OperationDefinition {")
        lines.append("  readonly code: OperationCode;")
        lines.append("  readonly name: string;")
        lines.append("  readonly objectCode: string;")
        lines.append("  readonly operationType: string;")
        lines.append("  readonly enabled: boolean;")
        lines.append("  readonly preconditionExpression: string;")
        lines.append("}")
        lines.append("")
        lines.append("export const OPERATIONS: Record<OperationCode, OperationDefinition> = {")
        for operation in sorted(operation_types, key=lambda item: item["code"]):
            lines.append(
                "  "
                + _literal(operation["code"])
                + f": {{ code: {_literal(operation['code'])}, name: {_literal(operation['name'])}, "
                + f"objectCode: {_literal(operation['objectCode'])}, operationType: {_literal(operation['operationType'])}, "
                + f"enabled: {'true' if operation['enabled'] else 'false'}, "
                + f"preconditionExpression: {_literal(operation.get('preconditionExpression') or '')} }},"
            )
        lines.append("};")
        lines.append("")

    metrics = detail.get("metrics", [])
    if metrics:
        metric_codes = " | ".join(_literal(item["code"]) for item in sorted(metrics, key=lambda item: item["code"]))
        lines.append("/** 本体声明的指标口径。 */")
        lines.append(f"export type MetricCode = {metric_codes};")
        lines.append("")
        lines.append("export interface MetricDefinition {")
        lines.append("  readonly code: MetricCode;")
        lines.append("  readonly name: string;")
        lines.append("  readonly objectCode: string;")
        lines.append("  readonly formula: string;")
        lines.append('  readonly status: "draft" | "certified" | "deprecated";')
        lines.append("}")
        lines.append("")
        lines.append("export const METRICS: Record<MetricCode, MetricDefinition> = {")
        for metric in sorted(metrics, key=lambda item: item["code"]):
            lines.append(
                "  "
                + _literal(metric["code"])
                + f": {{ code: {_literal(metric['code'])}, name: {_literal(metric['name'])}, "
                + f"objectCode: {_literal(metric['objectCode'])}, formula: {_literal(metric['formula'])}, "
                + f"status: {_literal(metric['status'])} }},"
            )
        lines.append("};")
        lines.append("")

    for item in objects:
        code = item["code"]
        interface = names[code]
        fields = [attribute["code"] for attribute in attributes_by_object.get(code, [])]
        fields += [relation["code"] for relation in relations_by_source.get(code, [])]
        if len(fields) != len(set(fields)):
            raise CodegenError(f"生成字段名冲突: {code}。属性与关系编码必须互不重复。")
        caption = item["name"] + (f" —— {item['description']}" if item["description"] else "")
        lines.append(f"/** {_comment(caption)} */")
        lines.append(f"export interface {interface} {{")

        for attribute in attributes_by_object.get(code, []):
            lines.extend(_attribute_field(attribute, value_types, value_type_names))

        for relation in relations_by_source.get(code, []):
            lines.extend(_relation_field(relation, names))

        lines.append("}")
        lines.append("")

        codes = [rule["code"] for rule in rules_by_object.get(code, [])]
        if codes:
            union = " | ".join(_literal(value) for value in sorted(codes))
            lines.append(f"/** {_comment(item['name'])}本地声明的已启用规则编码。 */")
            lines.append(f"export type {interface}RuleCode = {union};")
            lines.append("")

    lines.extend(_client_section(ontology, objects))
    return "\n".join(lines).rstrip() + "\n"


def _attribute_field(
    attribute: dict[str, Any],
    value_types: dict[str, dict[str, Any]],
    value_type_names: dict[str, str],
) -> list[str]:
    data_type = (attribute.get("dataType") or "").strip().lower()
    ts_type = TS_BY_DATA_TYPE.get(data_type, "string")
    value_type = value_types.get(attribute.get("valueTypeCode") or "")
    if value_type and value_type.get("enumValues"):
        ts_type = value_type_names[value_type["code"]]
    optional = "" if attribute.get("required") else "?"

    notes = []
    if attribute.get("name"):
        notes.append(attribute["name"])
    if attribute.get("unit"):
        # Without the unit a number is uninterpretable, and the platform refuses
        # cross-dimension comparison precisely because callers get this wrong.
        notes.append(f"单位: {attribute['unit']}")
    if attribute.get("derivedExpression"):
        # Derived attributes are computed by the platform. Writing one back is meaningless,
        # and a developer who does not know it is derived will try.
        notes.append(f"派生（只读）: {attribute['derivedExpression']}")
    if data_type in _TYPE_NOTES:
        notes.append(_TYPE_NOTES[data_type])
    if value_type:
        notes.append(f"值类型: {value_type['code']}")
        if value_type.get("pattern"):
            notes.append(f"正则: {value_type['pattern']}")
        if value_type.get("minValue") is not None or value_type.get("maxValue") is not None:
            notes.append(f"范围: {value_type.get('minValue')}..{value_type.get('maxValue')}")
        if value_type.get("minLength") is not None or value_type.get("maxLength") is not None:
            notes.append(f"长度: {value_type.get('minLength')}..{value_type.get('maxLength')}")

    readonly = "readonly " if attribute.get("derivedExpression") else ""
    field = f"  {readonly}{_field_name(attribute['code'])}{optional}: {ts_type};"
    if notes:
        return [f"  /** {_comment('；'.join(notes))} */", field]
    return [field]


def _relation_field(relation: dict[str, Any], names: dict[str, str]) -> list[str]:
    """A relation as a typed field, shaped by its declared cardinality.

    Typed as the target object rather than as `number`, which is the single most useful thing
    generation adds: a hand-written mirror types every foreign key as a number, so nothing
    stops a developer passing a contract id where a customer is expected.
    """
    target = names[relation["targetCode"]]
    cardinality = (relation.get("cardinality") or "").strip()
    plural = cardinality in ("one_to_many", "many_to_many")
    # Always optional. A relation field is injected by the platform at assessment time, so a
    # caller constructing an object for a form never has it -- declaring it required would
    # make every construction site a type error for a field they must not supply.

    notes = [relation["name"]]
    if cardinality:
        notes.append(f"基数: {cardinality}")
    if relation.get("relationKind"):
        notes.append(f"强弱: {relation['relationKind']}")
    notes.append("由平台在研判时按声明注入，不必自行拼接")

    field_type = f"{target}[]" if plural else target
    return [
        f"  /** {_comment('；'.join(notes))} */",
        f"  {_field_name(relation['code'])}?: {field_type};",
    ]


def _client_section(ontology: dict[str, Any], objects: list[dict[str, Any]]) -> list[str]:
    """Expose the assessment wire shape; leave extensible explanation/event bodies unknown."""
    union = " | ".join(_literal(item["code"]) for item in objects)
    return [
        "/** 本体中的业务对象编码。 */",
        f"export type ObjectCode = {union};",
        "",
        f"const ONTOLOGY_ID = {ontology['id']};",
        "",
        *textwrap.dedent("""\
            export type Decision = "approved" | "review" | "blocked";

            /** assess 接口的原始规则结论，不经过控制台的字段归一化。 */
            export interface RuleResult {
              ruleCode: string;
              ruleName: string;
              ruleType: string;
              severity: "blocking" | "warning" | "info";
              passed: boolean;
              skipped: boolean;
              evaluationError: string;
              explanation: string;
              naturalLanguage: string;
              inheritedFrom: string;
            }

            export interface Assessment {
              semanticKernel: {
                ontologyId: number;
                ontologyVersion: string;
                objectCode: ObjectCode;
                instanceId: string;
                /** 空字符串表示当前时刻的判定。 */
                asOf: string;
                temporalAttributes: string[];
              };
              decision: {
                status: Decision;
                recommendation: string;
                recommendationCode: string;
                decisionId: string;
              };
              ruleResults: RuleResult[];
              explanation: unknown;
              relatedContext: Record<string, unknown>;
              crossSource: Record<string, unknown>;
            }

            export interface ExplainedAttribute {
              attributeCode: string;
              attributeName: string;
              sourceColumn: string;
              unit: string;
              unitName: string;
              derived: boolean;
              derivedExpression: string;
              value: unknown;
              error?: string;
              stateName?: string;
              fromHistory?: boolean;
            }

            export interface ExplainedAggregate {
              name: string;
              definition: string;
              value: unknown;
              rowCount: number;
              truncated: boolean;
              error: string;
            }

            export interface TimelineEntry {
              eventCode: string;
              eventName: string;
              category: string;
              categoryLabel: string;
              actor: string;
              occurredAt: string;
            }

            export interface InstanceExplanation {
              ontology: { id: number; name: string; version: string };
              object: { code: string; name: string };
              objectCode: ObjectCode;
              instanceId: string;
              source: { table: string; primaryKey: string; instanceId: string };
              asOf: string;
              attributes: ExplainedAttribute[];
              aggregates: ExplainedAggregate[];
              ancestors: string[];
              timeline: TimelineEntry[];
              explanation: string;
              explanationParts?: Array<{ code: string; text: string } & Record<string, string | number>>;
            }

            export interface TimelineEvent extends TimelineEntry {
              id: number;
              payload: Record<string, unknown>;
              payloadWarning: string;
              recordedAt: string;
              correlationId: string;
            }

            export interface EventHistory {
              items: TimelineEvent[];
              total: number;
              truncated: boolean;
            }

            /** request 返回解码后的 JSON；非成功响应必须抛错。 */
            export interface Transport {
              request(method: string, path: string, body?: unknown): Promise<unknown>;
            }

            export class OntologyApiError extends Error {
              readonly status: number;
              readonly payload: unknown;
              constructor(status: number, payload: unknown) {
                const detail = payload !== null && typeof payload === "object" && "detail" in payload
                  ? payload.detail : payload;
                super(typeof detail === "string" ? detail : `HTTP ${status}`);
                this.name = "OntologyApiError";
                this.status = status;
                this.payload = payload;
              }
            }

            /** baseUrl 是服务来源（不含 /api 或 /v1）；令牌在每次请求时取得。 */
            export class FetchTransport implements Transport {
              private readonly baseUrl: string;
              private readonly token: () => string;
              constructor(baseUrl = "", token: () => string = () => "") {
                this.baseUrl = baseUrl.replace(/\\/+$/, "");
                this.token = token;
              }
              async request(method: string, path: string, body?: unknown): Promise<unknown> {
                const headers: Record<string, string> = { Accept: "application/json" };
                const token = this.token();
                if (token) headers.Authorization = `Bearer ${token}`;
                if (body !== undefined) headers["Content-Type"] = "application/json";
                const response = await fetch(`${this.baseUrl}${path}`, {
                  method, headers, credentials: "omit",
                  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
                });
                const text = await response.text();
                let payload: unknown = null;
                try { payload = text ? JSON.parse(text) : null; }
                catch {
                  if (response.ok) throw new OntologyApiError(response.status, "Expected a JSON response");
                  // A gateway's HTML/text error body is not part of the API contract.
                  payload = null;
                }
                if (!response.ok) throw new OntologyApiError(response.status, payload);
                return payload;
              }
            }

            export class OntologyClient {
              private readonly transport: Transport;
              constructor(transport: Transport) { this.transport = transport; }

              /** 调用当前服务并记录判定；asOf 是实例值的回溯时刻。 */
              async assess(objectCode: ObjectCode, instanceId: string, asOf?: string): Promise<Assessment> {
                const query = new URLSearchParams({ ontologyId: String(ONTOLOGY_ID) });
                if (asOf) query.set("asOf", asOf);
                return (await this.transport.request(
                  "POST",
                  `/v1/semantic/objects/${encodeURIComponent(objectCode)}/instances/${encodeURIComponent(instanceId)}/assess?${query}`,
                )) as Assessment;
              }

              async explain(objectCode: ObjectCode, instanceId: string, asOf?: string): Promise<InstanceExplanation> {
                const query = new URLSearchParams({ ontologyId: String(ONTOLOGY_ID) });
                if (asOf) query.set("asOf", asOf);
                return (await this.transport.request(
                  "GET",
                  `/v1/semantic/objects/${encodeURIComponent(objectCode)}/instances/${encodeURIComponent(instanceId)}/explain?${query}`,
                )) as InstanceExplanation;
              }

              async timeline(objectCode: ObjectCode, instanceId: string): Promise<EventHistory> {
                return (await this.transport.request(
                  "GET",
                  `/v1/ontologies/${ONTOLOGY_ID}/objects/${encodeURIComponent(objectCode)}/instances/${encodeURIComponent(instanceId)}/events`,
                )) as EventHistory;
              }
            }
            """).splitlines(),
    ]


def write_typescript(
    platform_db: PlatformDb,
    ontology_id: int,
    output: Path | str,
    *,
    allow_draft: bool = False,
) -> dict[str, Any]:
    """Generate and write, overwriting any existing output.

    Overwriting is correct here and wrong in `scaffold.py`, and the difference is what the
    output *is*: a scaffold is a starting point the user then owns, while generated types are
    a projection of the ontology that must be regenerated whenever it changes. Refusing to
    overwrite would make a stale projection the default.
    """
    content = generate_typescript(platform_db, ontology_id, allow_draft=allow_draft)
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    existed = destination.exists()
    destination.write_text(content, encoding="utf-8")
    return {
        "ontologyId": ontology_id,
        "output": str(destination.resolve()),
        "bytes": len(content.encode("utf-8")),
        "overwritten": existed,
    }
