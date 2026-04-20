import ast
import operator


_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}

_UNARY_OPERATORS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Not: operator.not_,
}

_COMPARISON_OPERATORS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
}


class UnsafeRuleError(ValueError):
    """Raised when a rule expression uses unsupported syntax."""


def evaluate_condition(expression, context):
    """Safely evaluates a limited arithmetic and boolean expression."""
    if not isinstance(expression, str) or not expression.strip():
        raise UnsafeRuleError("Rule condition must be a non-empty string.")

    try:
        parsed = ast.parse(expression, mode='eval')
    except SyntaxError as exc:
        raise UnsafeRuleError(f"Invalid rule syntax: {exc.msg}") from exc

    return bool(_evaluate_node(parsed.body, context))


def _evaluate_node(node, context):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (bool, int, float)):
            return node.value
        raise UnsafeRuleError(f"Unsupported constant type: {type(node.value).__name__}")

    if isinstance(node, ast.Name):
        if node.id not in context:
            raise UnsafeRuleError(f"Unknown variable '{node.id}' in rule condition.")
        return context[node.id]

    if isinstance(node, ast.BinOp):
        operator_type = type(node.op)
        if operator_type not in _BINARY_OPERATORS:
            raise UnsafeRuleError(f"Unsupported operator: {operator_type.__name__}")
        left = _evaluate_node(node.left, context)
        right = _evaluate_node(node.right, context)
        return _BINARY_OPERATORS[operator_type](left, right)

    if isinstance(node, ast.UnaryOp):
        operator_type = type(node.op)
        if operator_type not in _UNARY_OPERATORS:
            raise UnsafeRuleError(f"Unsupported unary operator: {operator_type.__name__}")
        operand = _evaluate_node(node.operand, context)
        return _UNARY_OPERATORS[operator_type](operand)

    if isinstance(node, ast.BoolOp):
        values = [_evaluate_node(value, context) for value in node.values]
        if isinstance(node.op, ast.And):
            return all(values)
        if isinstance(node.op, ast.Or):
            return any(values)
        raise UnsafeRuleError(f"Unsupported boolean operator: {type(node.op).__name__}")

    if isinstance(node, ast.Compare):
        left = _evaluate_node(node.left, context)
        for operator_node, comparator in zip(node.ops, node.comparators):
            operator_type = type(operator_node)
            if operator_type not in _COMPARISON_OPERATORS:
                raise UnsafeRuleError(f"Unsupported comparison operator: {operator_type.__name__}")
            right = _evaluate_node(comparator, context)
            if not _COMPARISON_OPERATORS[operator_type](left, right):
                return False
            left = right
        return True

    raise UnsafeRuleError(f"Unsupported rule syntax: {type(node).__name__}")