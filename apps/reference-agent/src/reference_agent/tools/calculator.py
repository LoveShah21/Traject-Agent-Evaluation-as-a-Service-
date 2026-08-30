import ast
import operator
from typing import Any, Union


_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> Union[int, float]:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value)}")
    elif isinstance(node, ast.BinOp):
        op_type = type(node.op)
        if op_type not in _OPERATORS:
            raise ValueError(f"Unsupported binary operator: {op_type}")
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if op_type == ast.Div and right == 0:
            raise ZeroDivisionError("Division by zero in calculator tool")
        return _OPERATORS[op_type](left, right)
    elif isinstance(node, ast.UnaryOp):
        op_type = type(node.op)
        if op_type not in _OPERATORS:
            raise ValueError(f"Unsupported unary operator: {op_type}")
        operand = _eval_node(node.operand)
        return _OPERATORS[op_type](operand)
    else:
        raise ValueError(f"Unsupported expression node: {type(node)}")


def calculate(expression: str) -> dict:
    """Safely calculates the result of a mathematical expression."""
    clean_expr = expression.strip()
    try:
        parsed = ast.parse(clean_expr, mode="eval")
        result = _eval_node(parsed.body)
        return {
            "expression": clean_expr,
            "result": result,
            "status": "success"
        }
    except ZeroDivisionError as e:
        return {
            "expression": clean_expr,
            "error": str(e),
            "status": "error"
        }
    except Exception as e:
        return {
            "expression": clean_expr,
            "error": f"Calculation error: {str(e)}",
            "status": "error"
        }
