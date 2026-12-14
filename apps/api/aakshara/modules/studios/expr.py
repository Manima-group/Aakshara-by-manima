"""Restricted, typed expression evaluator for conditions (forms visibility, workflow/automation conditions).

Parses with ast.parse(mode="eval") and walks an allowlist of node types. Never calls eval/exec, never
resolves attributes, subscripts, calls or dunder names. Comparisons require compatible types.
Grammar: literals (int, float, str, bool, None), variable names from the supplied context,
`and`/`or`/`not`, comparisons (== != < <= > >= in, not in), + - * / on numbers, list literals for `in`.
"""
from __future__ import annotations

import ast
import numbers

MAX_LEN = 500
MAX_NODES = 60


class ExprError(ValueError):
    pass


_ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.Compare, ast.Eq, ast.NotEq,
            ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Name, ast.Load, ast.Constant, ast.BinOp, ast.Add,
            ast.Sub, ast.Mult, ast.Div, ast.List, ast.Tuple)


def parse(src: str) -> ast.Expression:
    if not isinstance(src, str) or not src.strip() or len(src) > MAX_LEN:
        raise ExprError("expression empty or too long")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ExprError("invalid expression syntax") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise ExprError("expression too complex")
    for n in nodes:
        if not isinstance(n, _ALLOWED):
            raise ExprError(f"construct not allowed: {type(n).__name__}")
        if isinstance(n, ast.Name) and (n.id.startswith("_") or len(n.id) > 60):
            raise ExprError("invalid variable name")
        if isinstance(n, ast.Constant) and not isinstance(n.value, (int, float, str, bool, type(None))):
            raise ExprError("constant type not allowed")
    return tree


def variables(src: str) -> set[str]:
    return {n.id for n in ast.walk(parse(src)) if isinstance(n, ast.Name)}


def _num(v) -> bool:
    return isinstance(v, numbers.Number) and not isinstance(v, bool)


def _ev(n, ctx: dict):
    if isinstance(n, ast.Expression):
        return _ev(n.body, ctx)
    if isinstance(n, ast.Constant):
        return n.value
    if isinstance(n, ast.Name):
        if n.id in ("true", "True"):
            return True
        if n.id in ("false", "False"):
            return False
        return ctx.get(n.id)
    if isinstance(n, (ast.List, ast.Tuple)):
        return [_ev(e, ctx) for e in n.elts]
    if isinstance(n, ast.BoolOp):
        vals = [bool(_ev(v, ctx)) for v in n.values]
        return all(vals) if isinstance(n.op, ast.And) else any(vals)
    if isinstance(n, ast.UnaryOp):
        v = _ev(n.operand, ctx)
        if isinstance(n.op, ast.Not):
            return not v
        if not _num(v):
            raise ExprError("negation requires a number")
        return -v
    if isinstance(n, ast.BinOp):
        a, b = _ev(n.left, ctx), _ev(n.right, ctx)
        if not (_num(a) and _num(b)):
            raise ExprError("arithmetic requires numbers")
        if isinstance(n.op, ast.Add):
            return a + b
        if isinstance(n.op, ast.Sub):
            return a - b
        if isinstance(n.op, ast.Mult):
            return a * b
        if b == 0:
            raise ExprError("division by zero")
        return a / b
    if isinstance(n, ast.Compare):
        left = _ev(n.left, ctx)
        for op, comp in zip(n.ops, n.comparators, strict=True):
            right = _ev(comp, ctx)
            if isinstance(op, (ast.In, ast.NotIn)):
                if not isinstance(right, (list, str)):
                    raise ExprError("'in' requires a list or text")
                ok = left in right
                ok = ok if isinstance(op, ast.In) else not ok
            else:
                if left is None or right is None:
                    ok = (left is right) if isinstance(op, ast.Eq) else (left is not right) if isinstance(op, ast.NotEq) else False
                else:
                    if (_num(left) != _num(right)) or (not _num(left) and type(left) is not type(right)):
                        raise ExprError("type mismatch in comparison")
                    ok = {ast.Eq: left == right, ast.NotEq: left != right}.get(type(op))
                    if ok is None:
                        if isinstance(left, bool):
                            raise ExprError("ordering not allowed on booleans")
                        ok = {ast.Lt: left < right, ast.LtE: left <= right, ast.Gt: left > right,
                              ast.GtE: left >= right}[type(op)]
            if not ok:
                return False
            left = right
        return True
    raise ExprError("unsupported construct")


def evaluate(src: str, ctx: dict) -> bool:
    return bool(_ev(parse(src), ctx))
