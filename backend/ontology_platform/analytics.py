"""Grounded analytical queries: a question becomes a visible plan, SQL and chart.

The platform already knows which table and column back an object and attribute, and a metric
declares the one agreed way to combine them. This module turns those declarations into a
read-only query:

question -> resolved metric/object -> compiled filter -> parameterised SQL -> rows -> chart

Nothing is inferred from sample rows and no caller-supplied SQL is accepted. The only
expressions compiled are the metric filter and the role's row-level visibility filter, both
through a small AST whitelist that maps business attribute names to quoted source columns.

## SQL is generated, never accepted

The question and the metric are data. Identifiers come from scanned source metadata and are
quoted by the dialect profile; literals become bound parameters. An expression that mentions a
derived attribute with no storage column, calls a function, or reaches outside the whitelist is
refused instead of degraded into a broader query. That distinction matters most for a row
filter: widening it silently would turn "I cannot answer this safely" into a data leak.

## Permissions are part of the plan

The role capability and its row-level filter are resolved first. The capability must allow
reading the object, and the row filter is ANDed into the generated SQL. A failed filter
compilation refuses the query. The plan is therefore the exact query the caller may run, not a
UI hint that execution may later ignore.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from .adapters import get_adapter
from .auth import format_moment, utc_now
from .context import PlatformDb
from .database import connect, last_insert_id
from .schema import SchemaBundle, table_exists
from .sql_dialects import resolve_dialect
from .workflow_permission import check_permission

__all__ = [
    "CHART_TYPES",
    "SCHEMA",
    "AnalyticsError",
    "compile_filter_sql",
    "create_bookmark",
    "delete_bookmark",
    "execute_query",
    "init_analytics_schema",
    "list_bookmarks",
    "plan_query",
    "run_bookmark",
]

CHART_TYPES = ("kpi", "bar", "line", "table")
AGGREGATION_KEYWORDS = {
    "count": ("多少", "数量", "个数", "几份", "几条", "计数", "count", "how many"),
    "sum": ("合计", "总计", "总额", "总和", "求和", "加总", "sum", "total"),
    "avg": ("平均", "均值", "average", "avg"),
    "max": ("最大", "最高", "最多", "max", "highest"),
    "min": ("最小", "最低", "最少", "min", "lowest"),
}
_NUMERIC_TYPES = frozenset({"integer", "number"})
_ORDERED_TYPES = frozenset({"integer", "number", "date", "datetime"})
_TEXT_TYPES = frozenset({"text", "string", "date", "datetime"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_PLACEHOLDER = re.compile(r"\{\w+\}")

SCHEMA = SchemaBundle(
    name="analytics",
    tables=(
        {
            "sqlite": """
            create table if not exists analytics_bookmark (
                id integer primary key autoincrement,
                ontology_id integer not null references ontology(id) on delete cascade,
                name text not null,
                question text not null default '',
                metric_code text not null default '',
                chart_type text not null default 'bar',
                chart_spec text not null default '{}',
                query_plan text not null default '{}',
                created_by text not null default '',
                created_at text not null default current_timestamp,
                updated_at text not null default current_timestamp,
                unique(ontology_id, name)
            )""",
            "postgresql": """
            create table if not exists analytics_bookmark (
                id serial primary key,
                ontology_id integer not null references ontology(id) on delete cascade,
                name text not null,
                question text not null default '',
                metric_code text not null default '',
                chart_type text not null default 'bar',
                chart_spec text not null default '{}',
                query_plan text not null default '{}',
                created_by text not null default '',
                created_at timestamp not null default current_timestamp,
                updated_at timestamp not null default current_timestamp,
                unique(ontology_id, name)
            )""",
            "mysql": """
            create table if not exists analytics_bookmark (
                id integer primary key auto_increment,
                ontology_id integer not null references ontology(id) on delete cascade,
                name varchar(255) not null,
                question text not null,
                metric_code varchar(100) not null default (''),
                chart_type varchar(50) not null default 'bar',
                chart_spec text not null,
                query_plan text not null,
                created_by varchar(255) not null default (''),
                created_at datetime not null default current_timestamp,
                updated_at datetime not null default current_timestamp,
                unique key uq_analytics_bookmark (ontology_id, name)
            )""",
        },
    ),
    table_names=("analytics_bookmark",),
)


class AnalyticsError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def init_analytics_schema(conn: Any) -> None:
    SCHEMA.apply(conn)


def _json_value(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return str(value)


def _load_model(conn: Any, ontology_id: int, object_code: str = "") -> dict[str, Any]:
    ontology = conn.execute("select * from ontology where id = ?", (ontology_id,)).fetchone()
    if ontology is None:
        raise AnalyticsError(f"本体不存在: {ontology_id}", 404)
    if not object_code:
        raise AnalyticsError("请提供业务对象或可匹配的指标。")
    row = conn.execute(
        """
        select bo.*, st.table_name, st.primary_key, st.data_source_id,
               ds.source_type, ds.connection_uri, ds.name as data_source_name
        from business_object bo
        left join source_table st on st.id = bo.source_table_id
        left join data_source ds on ds.id = st.data_source_id
        where bo.ontology_id = ? and bo.code = ?
        """,
        (ontology_id, object_code),
    ).fetchone()
    if row is None:
        raise AnalyticsError(f"业务对象不存在: {object_code}", 404)
    attributes = [
        dict(item)
        for item in conn.execute(
            """
            select ba.code, ba.name, ba.data_type, ba.unit, ba.derived_expression,
                   sc.column_name, sc.data_type as source_data_type
            from business_attribute ba
            left join source_column sc on sc.id = ba.source_column_id
            where ba.object_id = ?
            order by ba.id
            """,
            (int(row["id"]),),
        ).fetchall()
    ]
    metrics = (
        [
            dict(item)
            for item in conn.execute(
                "select * from business_metric where ontology_id = ? and object_code = ? order by code",
                (ontology_id, object_code),
            ).fetchall()
        ]
        if table_exists(conn, "business_metric")
        else []
    )
    return {
        "ontology": dict(ontology),
        "object": dict(row),
        "attributes": attributes,
        "metrics": metrics,
    }


def _objects(conn: Any, ontology_id: int) -> list[dict[str, Any]]:
    return [
        dict(row)
        for row in conn.execute(
            "select code, name from business_object where ontology_id = ? order by code",
            (ontology_id,),
        ).fetchall()
    ]


def _all_metrics(conn: Any, ontology_id: int) -> list[dict[str, Any]]:
    if not table_exists(conn, "business_metric"):
        return []
    return [
        dict(row)
        for row in conn.execute(
            "select * from business_metric where ontology_id = ? order by object_code, code",
            (ontology_id,),
        ).fetchall()
    ]


def _compile_expression(
    expression: str,
    columns: dict[str, str],
    *,
    quote: Any,
    placeholder: Any,
) -> tuple[str, list[Any]]:
    text = (expression or "").strip()
    if not text:
        return "", []
    normalized = re.sub(r"\bnull\b", "None", text)
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as error:
        raise AnalyticsError(f"过滤表达式语法错误: {error.msg}") from None
    params: list[Any] = []

    def bind(value: Any) -> str:
        params.append(value)
        return placeholder(len(params))

    def walk(node: ast.AST) -> str:
        if isinstance(node, ast.BoolOp):
            operator = " and " if isinstance(node.op, ast.And) else " or "
            return "(" + operator.join(walk(value) for value in node.values) + ")"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return f"(not {walk(node.operand)})"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return f"(-{walk(node.operand)})"
        if isinstance(node, ast.BinOp):
            arithmetic = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%"}
            arithmetic_operator = arithmetic.get(type(node.op))
            if arithmetic_operator is None:
                raise AnalyticsError("过滤表达式包含不支持的算术运算。")
            return f"({walk(node.left)} {arithmetic_operator} {walk(node.right)})"
        if isinstance(node, ast.Compare):
            comparisons: dict[type[ast.cmpop], str] = {
                ast.Eq: "=",
                ast.NotEq: "<>",
                ast.Lt: "<",
                ast.LtE: "<=",
                ast.Gt: ">",
                ast.GtE: ">=",
            }
            parts: list[str] = []
            left = node.left
            for op, comparator in zip(node.ops, node.comparators, strict=False):
                if isinstance(op, (ast.Is, ast.IsNot)):
                    if not (isinstance(comparator, ast.Constant) and comparator.value is None):
                        raise AnalyticsError("过滤表达式中的 is/is not 仅支持与 null 比较。")
                    parts.append(f"({walk(left)} is {'not ' if isinstance(op, ast.IsNot) else ''}null)")
                elif type(op) in comparisons:
                    parts.append(f"({walk(left)} {comparisons[type(op)]} {walk(comparator)})")
                else:
                    raise AnalyticsError("过滤表达式包含不支持的比较运算。")
                left = comparator
            return " and ".join(parts)
        if isinstance(node, ast.Name):
            column = columns.get(node.id)
            if not column:
                raise AnalyticsError(f"过滤表达式引用了没有存储字段的属性: {node.id}")
            return quote(column)
        if isinstance(node, ast.Constant):
            if node.value is None:
                return "null"
            if isinstance(node.value, bool):
                return bind(int(node.value))
            if isinstance(node.value, (str, int, float)):
                return bind(node.value)
            raise AnalyticsError("过滤表达式包含不支持的字面量。")
        raise AnalyticsError(f"过滤表达式包含不支持的节点: {type(node).__name__}")

    return walk(tree.body), params


def compile_filter_sql(
    expression: str,
    columns: dict[str, str],
    *,
    dialect: str = "sqlite",
) -> tuple[str, list[Any]]:
    """Compile one business filter to parameterised SQL; public for tests and MCP clients."""
    profile = resolve_dialect(dialect)
    return _compile_expression(
        expression,
        columns,
        quote=profile.quote,
        placeholder=lambda position: profile.placeholder(position),
    )


def _choose_metric(
    question: str,
    metrics: list[dict[str, Any]],
    object_codes: list[str],
) -> dict[str, Any] | None:
    if not metrics:
        return None
    folded = question.casefold()
    scored: list[tuple[int, dict[str, Any]]] = []
    for metric in metrics:
        score = 0
        if metric["code"].casefold() in folded:
            score += 8
        if metric["name"].casefold() in folded:
            score += 8
        if metric["object_code"].casefold() in folded:
            score += 2
        if metric["object_code"] in object_codes:
            score += 1
        if score:
            scored.append((score, metric))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], item[1]["code"]))
    best_score, best = scored[0]
    if sum(1 for score, _ in scored if score == best_score) > 1:
        return None
    return best if best_score >= 2 else None


def _aggregation_from_question(question: str) -> str:
    folded = question.casefold()
    for aggregation, words in AGGREGATION_KEYWORDS.items():
        if any(word.casefold() in folded for word in words):
            return aggregation
    return ""


def _match_attribute(
    question: str, attributes: list[dict[str, Any]], *, numeric: bool = False
) -> dict[str, Any] | None:
    folded = question.casefold()
    matches = [
        item
        for item in attributes
        if item.get("column_name")
        and (not numeric or str(item.get("data_type")).lower() in _NUMERIC_TYPES)
        and (item["code"].casefold() in folded or str(item["name"]).casefold() in folded)
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _column_map(attributes: list[dict[str, Any]]) -> dict[str, str]:
    return {item["code"]: str(item["column_name"]) for item in attributes if item.get("column_name")}


def _chart(plan: dict[str, Any], rows: list[dict[str, Any]], chart_type: str = "") -> dict[str, Any]:
    override = chart_type.strip()
    if override and override not in CHART_TYPES:
        raise AnalyticsError(f"图表类型不受支持: {override}")
    dimensions = plan["dimensions"]
    kind = override or ("kpi" if not dimensions else "bar" if len(dimensions) == 1 else "table")
    x = dimensions[0] if dimensions else ""
    series = dimensions[1] if len(dimensions) > 1 else ""
    title = plan.get("metricName") or f"{plan['objectCode']} · {plan['aggregation']}"
    return {
        "type": kind,
        "title": title,
        "x": x,
        "y": "value",
        "series": series,
        "unit": plan.get("unit") or "",
        "rows": rows if kind in {"kpi", "bar", "line", "table"} else [],
    }


def _build_plan(
    platform_db: PlatformDb,
    conn: Any,
    ontology_id: int,
    question: str,
    *,
    role_code: str,
    metric_code: str = "",
    object_code: str = "",
    aggregation: str = "",
    measure_attribute_code: str = "",
    dimensions: list[str] | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    text = str(question or "").strip()
    if len(text) > 2000 or _CONTROL.search(text):
        raise AnalyticsError("问题最长 2000 字符，且不能包含控制字符。")
    all_metrics = _all_metrics(conn, ontology_id)
    metric: dict[str, Any] | None = None
    if metric_code:
        metric = next((item for item in all_metrics if item["code"] == metric_code), None)
        if metric is None:
            raise AnalyticsError(f"指标不存在: {metric_code}", 404)
        object_code = metric["object_code"]
    else:
        object_codes = [item["code"] for item in _objects(conn, ontology_id)]
        metric = _choose_metric(text, all_metrics, object_codes)
        if metric is not None:
            object_code = metric["object_code"]
    if not object_code and text:
        # A literal match over the model's own codes and names, not the glossary resolver:
        # a financial number should not be silently scoped by a loose synonym hit. The
        # glossary still helps the conversational route; here the object must be named or
        # the metric chosen.
        folded = text.casefold()
        matches = [
            item
            for item in _objects(conn, ontology_id)
            if item["code"].casefold() in folded or str(item["name"]).casefold() in folded
        ]
        if len(matches) == 1:
            object_code = matches[0]["code"]
    if not object_code:
        objects = _objects(conn, ontology_id)
        suggestions = [f"对象：{item['name']}（{item['code']}）" for item in objects[:5]]
        suggestions += [f"指标：{item['name']}（{item['code']}）" for item in all_metrics[:5]]
        return {
            "requiresClarification": True,
            "question": text,
            "plan": None,
            "chart": None,
            "suggestions": suggestions,
            "error": "无法从问题中确定业务对象。请点名对象，或直接选择下面的指标。",
        }

    model = _load_model(conn, ontology_id, object_code)
    attributes = model["attributes"]
    metrics_for_object = [item for item in all_metrics if item["object_code"] == object_code]
    if metric is None:
        metric = _choose_metric(text, metrics_for_object, [object_code])

    if metric is not None:
        aggregation_value = metric["aggregation"]
        measure_code = metric["measure_attribute_code"] or ""
        dimension_values = json.loads(metric["dimensions"] or "[]")
        filter_expression = metric["filter_expression"] or ""
        source = "metric"
        metric_code_value = metric["code"]
        metric_name = metric["name"]
        confidence = "high"
        warnings = [] if metric["status"] == "certified" else ["该指标尚未认证，结果用于探索而非正式口径。"]
    else:
        aggregation_value = aggregation or _aggregation_from_question(text)
        if not aggregation_value:
            return {
                "requiresClarification": True,
                "question": text,
                "plan": None,
                "chart": None,
                "suggestions": [f"指标：{item['name']}（{item['code']}）" for item in metrics_for_object[:5]]
                or ["先为这个对象声明一个指标，再问数。"],
                "error": "问题没有说明要计数、求和还是平均。请选择指标或说得更具体。",
            }
        numeric = aggregation_value in {"sum", "avg", "min", "max", "count_distinct"}
        chosen = _match_attribute(text, attributes, numeric=numeric)
        measure_code = measure_attribute_code or (chosen["code"] if chosen else "")
        if aggregation_value == "count":
            measure_code = ""
        if aggregation_value != "count" and not measure_code:
            candidates = [
                item
                for item in attributes
                if item.get("column_name")
                and (str(item.get("data_type")).lower() in (_NUMERIC_TYPES if numeric else _ORDERED_TYPES))
            ]
            if len(candidates) == 1:
                measure_code = candidates[0]["code"]
            else:
                names = "、".join(f"{item['name']}（{item['code']}）" for item in candidates[:6])
                return {
                    "requiresClarification": True,
                    "question": text,
                    "plan": None,
                    "chart": None,
                    "suggestions": [names] if names else [],
                    "error": "问题没有说明要对哪个属性取数，请点名度量属性。",
                }
        dimension_values = list(dimensions or [])
        if not dimension_values:
            dimension_values = [
                item["code"]
                for item in attributes
                if item.get("column_name")
                and str(item.get("data_type")).lower() in _TEXT_TYPES
                and (item["code"].casefold() in text.casefold() or str(item["name"]).casefold() in text.casefold())
            ][:2]
        filter_expression = ""
        source = "inferred"
        metric_code_value = ""
        metric_name = f"{model['object']['name']} · {aggregation_value}"
        confidence = "medium" if measure_code or aggregation_value == "count" else "low"
        warnings = ["这是按问题词和对象属性推断的口径，未使用已认证指标；把它保存为指标后再用于正式报表。"]

    columns = _column_map(attributes)
    measure = next((item for item in attributes if item["code"] == measure_code), None)
    if aggregation_value != "count" and (measure is None or not measure.get("column_name")):
        raise AnalyticsError(f"度量属性没有可查询的存储字段: {measure_code or '未选择'}")
    for dimension in dimension_values:
        dimension_item = next((item for item in attributes if item["code"] == dimension), None)
        if dimension_item is None or not dimension_item.get("column_name"):
            raise AnalyticsError(f"维度属性没有可查询的存储字段: {dimension}")

    permission = check_permission(
        platform_db,
        role_code,
        object_code,
        "read",
        ontology_id=ontology_id,
    )
    if not permission.get("allowed"):
        raise AnalyticsError(permission.get("reason") or "无权读取该业务对象", 403)
    row_filter = permission.get("filterExpression") or ""
    profile = resolve_dialect(model["object"]["source_type"])
    source_table = model["object"]["table_name"]
    if not source_table:
        raise AnalyticsError(f"业务对象未绑定来源表: {object_code}")

    clauses: list[str] = []
    params: list[Any] = []
    for expression in (filter_expression, row_filter):
        if expression:
            compiled, compiled_params = _compile_expression(
                expression,
                columns,
                quote=profile.quote,
                placeholder=lambda position: profile.placeholder(position),
            )
            # Numeric placeholders are positional across the whole statement, not per clause.
            if profile.paramstyle == "numeric":
                start = len(params)

                def shift(match: re.Match[str], offset: int = start) -> str:
                    return f":{int(match.group(1)) + offset}"

                compiled = re.sub(r":(\d+)", shift, compiled)
            clauses.append(compiled)
            params.extend(compiled_params)
    where = f" where {' and '.join(f'({clause})' for clause in clauses)}" if clauses else ""
    select_parts = [
        f"{profile.quote(columns[dimension])} as {profile.quote(dimension)}" for dimension in dimension_values
    ]
    if aggregation_value == "count":
        value_sql = "count(*)"
    else:
        assert measure is not None
        measure_column = profile.quote(str(measure["column_name"]))
        if aggregation_value == "count_distinct":
            value_sql = f"count(distinct {measure_column})"
        else:
            value_sql = f"{aggregation_value}({measure_column})"
    select_parts.append(f"{value_sql} as {profile.quote('value')}")
    group_by = (
        f" group by {', '.join(profile.quote(columns[dimension]) for dimension in dimension_values)}"
        if dimension_values
        else ""
    )
    order_by = f" order by {profile.quote('value')} desc" if dimension_values else ""
    safe_limit = max(1, min(int(limit or 200), 1000))
    sql = (
        f"select {', '.join(select_parts)} from {profile.quote(source_table)}"
        f"{where}{group_by}{order_by} {profile.limit_clause(safe_limit)}"
    )
    plan = {
        "source": source,
        "metricCode": metric_code_value,
        "metricName": metric_name,
        "objectCode": object_code,
        "objectName": model["object"]["name"],
        "aggregation": aggregation_value,
        "measureAttributeCode": measure_code,
        "dimensions": dimension_values,
        "filterExpression": filter_expression,
        "permissionFilterExpression": row_filter,
        "sql": sql,
        "parameters": params,
        "dialect": profile.name,
        "limit": safe_limit,
        "confidence": confidence,
        "warnings": warnings,
        "unit": (measure or {}).get("unit") or "",
        "explanation": [
            f"对象: {model['object']['name']} ({object_code})",
            f"来源表: {source_table}",
            f"聚合: {aggregation_value}" + (f"({measure_code})" if measure_code else ""),
            f"维度: {', '.join(dimension_values) if dimension_values else '无'}",
            f"过滤: {filter_expression or '无'}",
            f"行级权限过滤: {row_filter or '无'}",
        ],
    }
    return {
        "requiresClarification": False,
        "question": text,
        "plan": plan,
        "chart": _chart(plan, []),
        "suggestions": [],
        "error": "",
    }


def plan_query(
    platform_db: PlatformDb,
    ontology_id: int,
    question: str,
    *,
    role_code: str,
    metric_code: str = "",
    object_code: str = "",
    aggregation: str = "",
    measure_attribute_code: str = "",
    dimensions: list[str] | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        return _build_plan(
            platform_db,
            conn,
            ontology_id,
            question,
            role_code=role_code,
            metric_code=metric_code,
            object_code=object_code,
            aggregation=aggregation,
            measure_attribute_code=measure_attribute_code,
            dimensions=dimensions,
            limit=limit,
        )


def _execute(platform_db: PlatformDb, model_conn: Any, plan: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    model = _load_model(model_conn, int(plan["_ontologyId"]), plan["objectCode"])
    source_type = str(model["object"]["source_type"] or "")
    connection_uri = model["object"]["connection_uri"] or ""
    if not source_type or not connection_uri:
        raise AnalyticsError(f"业务对象未绑定可用数据源: {plan['objectCode']}")
    with get_adapter(source_type).runtime(connection_uri) as runtime:
        query = getattr(runtime, "query_rows", None)
        if not callable(query):
            raise AnalyticsError("该数据源适配器不支持分析查询。")
        try:
            rows = query(plan["sql"], tuple(plan["parameters"]))
        except NotImplementedError:
            raise AnalyticsError("该数据源适配器不支持分析查询。") from None
    normalized = [{key: _json_value(value) for key, value in row.items()} for row in rows]
    return normalized, len(rows) >= int(plan.get("limit") or 200)


def execute_query(
    platform_db: PlatformDb,
    ontology_id: int,
    question: str,
    *,
    role_code: str,
    metric_code: str = "",
    object_code: str = "",
    aggregation: str = "",
    measure_attribute_code: str = "",
    dimensions: list[str] | None = None,
    limit: int = 200,
    chart_type: str = "",
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        result = _build_plan(
            platform_db,
            conn,
            ontology_id,
            question,
            role_code=role_code,
            metric_code=metric_code,
            object_code=object_code,
            aggregation=aggregation,
            measure_attribute_code=measure_attribute_code,
            dimensions=dimensions,
            limit=limit,
        )
        if result["requiresClarification"]:
            return result
        plan = result["plan"]
        plan["_ontologyId"] = ontology_id
        try:
            rows, truncated = _execute(platform_db, conn, plan)
        finally:
            plan.pop("_ontologyId", None)
    result["rows"] = rows
    result["chart"] = _chart(plan, rows, chart_type)
    result["rowCount"] = len(rows)
    result["truncated"] = truncated
    return result


def _bookmark_row(row: Any) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "ontologyId": int(row["ontology_id"]),
        "name": row["name"],
        "question": row["question"],
        "metricCode": row["metric_code"],
        "chartType": row["chart_type"],
        "chartSpec": json.loads(row["chart_spec"] or "{}"),
        "queryPlan": json.loads(row["query_plan"] or "{}"),
        "createdBy": row["created_by"],
        "createdAt": str(row["created_at"]),
        "updatedAt": str(row["updated_at"]),
    }


def list_bookmarks(platform_db: PlatformDb, ontology_id: int) -> list[dict[str, Any]]:
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise AnalyticsError(f"本体不存在: {ontology_id}", 404)
        rows = conn.execute(
            "select * from analytics_bookmark where ontology_id = ? order by updated_at desc, id desc",
            (ontology_id,),
        ).fetchall()
        return [_bookmark_row(row) for row in rows]


def create_bookmark(
    platform_db: PlatformDb,
    ontology_id: int,
    *,
    name: str,
    question: str,
    role_code: str,
    metric_code: str = "",
    chart_type: str = "",
    limit: int = 200,
    actor: str = "system",
) -> dict[str, Any]:
    label = str(name or "").strip()
    if not label or len(label) > 255 or _CONTROL.search(label):
        raise AnalyticsError("看板名称须为 1 至 255 个字符，且不能包含控制字符。")
    kind = str(chart_type or "").strip()
    if kind and kind not in CHART_TYPES:
        raise AnalyticsError(f"图表类型不受支持: {kind}")
    with connect(platform_db) as conn:
        if conn.execute("select id from ontology where id = ?", (ontology_id,)).fetchone() is None:
            raise AnalyticsError(f"本体不存在: {ontology_id}", 404)
        if conn.execute(
            "select id from analytics_bookmark where ontology_id = ? and name = ?",
            (ontology_id, label),
        ).fetchone():
            raise AnalyticsError(f"看板名称已存在: {label}", 409)
        result = _build_plan(
            platform_db,
            conn,
            ontology_id,
            question,
            role_code=role_code,
            metric_code=metric_code,
            limit=limit,
        )
        if result["requiresClarification"]:
            raise AnalyticsError(result["error"])
        plan = result["plan"]
        chart = _chart(plan, [], kind)
        now = format_moment(utc_now())
        conn.execute(
            """
            insert into analytics_bookmark (
                ontology_id, name, question, metric_code, chart_type, chart_spec,
                query_plan, created_by, created_at, updated_at
            ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ontology_id,
                label,
                str(question or "").strip(),
                plan.get("metricCode") or "",
                chart["type"],
                json.dumps(chart, ensure_ascii=False),
                json.dumps(plan, ensure_ascii=False),
                actor,
                now,
                now,
            ),
        )
        bookmark_id = last_insert_id(conn)
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "create_analytics_bookmark",
                "analytics_bookmark",
                str(bookmark_id),
                json.dumps({"name": label, "metricCode": plan.get("metricCode") or ""}, ensure_ascii=False),
            ),
        )
        row = conn.execute("select * from analytics_bookmark where id = ?", (bookmark_id,)).fetchone()
        return _bookmark_row(row)


def run_bookmark(
    platform_db: PlatformDb,
    ontology_id: int,
    bookmark_id: int,
    *,
    role_code: str,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        row = conn.execute(
            "select * from analytics_bookmark where id = ? and ontology_id = ?",
            (bookmark_id, ontology_id),
        ).fetchone()
        if row is None:
            raise AnalyticsError(f"看板不存在: {bookmark_id}", 404)
        bookmark = dict(row)
        question = bookmark["question"]
        metric_code = bookmark["metric_code"]
        chart_type = bookmark["chart_type"]
    result = execute_query(
        platform_db,
        ontology_id,
        question,
        role_code=role_code,
        metric_code=metric_code,
        chart_type=chart_type,
    )
    result["bookmark"] = _bookmark_row(bookmark)
    return result


def delete_bookmark(
    platform_db: PlatformDb,
    ontology_id: int,
    bookmark_id: int,
    *,
    actor: str,
    is_admin: bool = False,
) -> dict[str, Any]:
    with connect(platform_db) as conn:
        row = conn.execute(
            "select * from analytics_bookmark where id = ? and ontology_id = ?",
            (bookmark_id, ontology_id),
        ).fetchone()
        if row is None:
            raise AnalyticsError(f"看板不存在: {bookmark_id}", 404)
        if row["created_by"] != actor and not is_admin:
            raise AnalyticsError("只有创建者或管理员可以删除该看板。", 403)
        conn.execute("delete from analytics_bookmark where id = ?", (bookmark_id,))
        conn.execute(
            "insert into audit_log (actor, action, target_type, target_id, detail) values (?, ?, ?, ?, ?)",
            (
                actor,
                "delete_analytics_bookmark",
                "analytics_bookmark",
                str(bookmark_id),
                json.dumps({"name": row["name"]}, ensure_ascii=False),
            ),
        )
        return {"deleted": True, "id": bookmark_id, "name": row["name"]}
