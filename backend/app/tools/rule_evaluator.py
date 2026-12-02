import json
from math import isfinite

from backend.app.domain.rules import Constant, Difference, Input, Rule, Scale, Sum
from backend.app.infra.settings import ROOT


def evaluate(expression, fields, depth=0):
    if depth > 12:
        raise ValueError("Rule expression exceeds nesting limit")
    if isinstance(expression, Constant):
        result = expression.value_mm
    elif isinstance(expression, Input):
        result = fields[expression.id]
    elif isinstance(expression, Scale):
        result = expression.factor * evaluate(expression.arg, fields, depth + 1)
    else:
        left = evaluate(expression.left, fields, depth + 1)
        right = evaluate(expression.right, fields, depth + 1)
        if isinstance(expression, Sum):
            result = left + right
        elif isinstance(expression, Difference):
            result = left - right
        else:
            raise ValueError("Unsupported expression operation")
    if not isfinite(result):
        raise ValueError("Rule evaluated to a non-finite value")
    return result


def inputs_for(expression):
    if isinstance(expression, Input):
        return {expression.id}
    if isinstance(expression, Scale):
        return inputs_for(expression.arg)
    if isinstance(expression, (Sum, Difference)):
        return inputs_for(expression.left) | inputs_for(expression.right)
    return set()


def history(split):
    if split not in ("train", "holdout"):
        raise ValueError("Unknown history split")
    return [json.loads(p.read_bytes()) for p in sorted((ROOT / "fixtures/history" / split).glob("*.json"))]


def evaluate_rule(rule: Rule, examples, tolerance_mm=.1):
    rows = []
    for example in examples:
        if rule.contexts and example["context"] not in rule.contexts:
            continue
        observed = example["points"][rule.target]
        if observed["frame"] != rule.frame:
            raise ValueError("Historical point frame does not match rule")
        predicted = evaluate(rule.expr, example["measurements"])
        error = abs(predicted - observed["value_mm"])
        rows.append({
            "program_id": example["program_id"], "program_revision": example["revision"],
            "expected_mm": predicted, "observed_mm": observed["value_mm"], "error_mm": error,
            "passed": error <= tolerance_mm, "context": example["context"], "tolerance_mm": tolerance_mm,
        })
    return rows
