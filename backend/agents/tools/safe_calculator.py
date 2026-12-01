"""Bounded numeric expression evaluation without Python code execution."""

import ast
import math
import operator
from typing import Any, Callable

_BINARY: dict[type, Callable[..., Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sum": sum,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _number(value: Any) -> int | float:
    if type(value) not in (int, float) or abs(value) > 1e100 or not math.isfinite(value):
        raise ValueError("Expected a finite, bounded real number")
    return value


def _evaluate(node: ast.AST) -> Any:
    if isinstance(node, ast.Constant):
        return _number(node.value)
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_number(_evaluate(item)) for item in node.elts]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _number(_evaluate(node.operand))
        return _number(-value if isinstance(node.op, ast.USub) else value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left = _number(_evaluate(node.left))
        right = _number(_evaluate(node.right))
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent exceeds calculator limit")
        return _number(_BINARY[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id not in _FUNCTIONS or node.keywords:
            raise ValueError("Unsupported calculator function")
        args = [_evaluate(arg) for arg in node.args]
        if node.func.id == "round" and len(args) == 2:
            if type(args[1]) is not int or abs(args[1]) > 100:
                raise ValueError("Rounding precision exceeds calculator limit")
        return _number(_FUNCTIONS[node.func.id](*args))
    raise ValueError("Unsupported calculator expression")


def evaluate_expression(expression: str) -> int | float:
    """Evaluate a bounded arithmetic expression using explicitly allowed AST nodes."""
    if len(expression) > 2048:
        raise ValueError("Expression exceeds calculator length limit")
    tree = ast.parse(expression.strip(), mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 128:
        raise ValueError("Expression exceeds calculator complexity limit")
    return _number(_evaluate(tree.body))
