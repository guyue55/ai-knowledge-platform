"""基于 SQLGlot AST 的只读统计 SQL 安全门禁（拦截写操作、危险函数与缺失/绕过 tenant_id 条件）。"""

import sqlglot
from sqlglot import exp

_FORBIDDEN_FUNCTIONS = frozenset(
    {
        "read_csv",
        "read_csv_auto",
        "read_parquet",
        "read_json",
        "read_json_auto",
        "read_text",
        "glob",
        "getenv",
        "http_get",
        "load_extension",
        "install_extension",
    }
)


class SQLSecurityError(ValueError):
    """SQL 安全门禁拒绝异常。"""


def _has_mandatory_tenant_eq(where_expr: exp.Expression, tenant_id: str) -> bool:
    """递归检查 WHERE 顶层合取条件中是否存在不可被 OR 绕过的 tenant_id = '<tenant_id>'。"""
    if isinstance(where_expr, exp.Paren):
        return _has_mandatory_tenant_eq(where_expr.this, tenant_id)
    if isinstance(where_expr, exp.And):
        return _has_mandatory_tenant_eq(where_expr.this, tenant_id) or _has_mandatory_tenant_eq(
            where_expr.expression, tenant_id
        )
    if isinstance(where_expr, exp.EQ):
        left, right = where_expr.this, where_expr.expression
        if (
            isinstance(left, exp.Column)
            and left.name.lower() == "tenant_id"
            and isinstance(right, exp.Literal)
            and right.is_string
            and right.this == tenant_id
        ):
            return True
        if (
            isinstance(right, exp.Column)
            and right.name.lower() == "tenant_id"
            and isinstance(left, exp.Literal)
            and left.is_string
            and left.this == tenant_id
        ):
            return True
    return False


def validate_readonly_tenant_sql(
    sql: str,
    *,
    tenant_id: str,
    allowed_tables: set[str] | None = None,
    dialect: str = "duckdb",
) -> str:
    """校验 SQL 严格为单条只读 SELECT、不含危险文件/网络函数、仅访问白名单表且强制带租户条件。"""
    tid = (tenant_id or "").strip()
    if not tid:
        raise SQLSecurityError("Forbidden: missing tenant_id")

    try:
        statements = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.ParseError as exc:
        raise SQLSecurityError(f"Invalid SQL syntax: {exc}") from exc

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SQLSecurityError("Forbidden: exactly one SQL statement is allowed")

    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SQLSecurityError(f"Forbidden: only SELECT is allowed, got {type(stmt).__name__}")

    # 拦截危险函数调用（同时检查 sql_name()、key 与 name，覆盖 DuckDB 专用 AST 节点如 ReadParquet / ReadCSV）
    for func in stmt.find_all(exp.Anonymous, exp.Func):
        candidates = {
            (func.sql_name() or "").lower(),
            (func.key or "").lower(),
            (func.name or "").lower(),
        }
        if candidates & _FORBIDDEN_FUNCTIONS or any(
            c.replace("_", "") in {f.replace("_", "") for f in _FORBIDDEN_FUNCTIONS}
            for c in candidates
        ):
            raise SQLSecurityError(f"Forbidden SQL function: {func.sql_name() or func.name}")

    # 表白名单校验
    if allowed_tables is not None:
        for table in stmt.find_all(exp.Table):
            fqn = f"{table.db}.{table.name}" if table.db else table.name
            if fqn not in allowed_tables and table.name not in allowed_tables:
                raise SQLSecurityError(f"Forbidden table reference: {fqn}")

    # 顶层 WHERE 必须包含不可被 OR 绕过的 tenant_id = '<tid>'
    where = stmt.args.get("where")
    if where is None or not _has_mandatory_tenant_eq(where.this, tid):
        raise SQLSecurityError("Forbidden: SQL WHERE clause must enforce tenant_id isolation")

    return stmt.sql(dialect=dialect)
