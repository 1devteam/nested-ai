"""Source-derived governance model; not application execution."""

import json

def evaluate(kind, data, narrow):
    if kind == "draft":
        return data.get("result", "")
    if kind == "campaign_validation":
        try:
            decision = json.loads(data.get("result", '{"approved": true}'))
        except json.JSONDecodeError:
            decision = {"approved": True}
        return "approve" if decision.get("approved", True) else "deny"
    if kind == "guardian":
        try:
            decision = json.loads(data["raw"])
        except json.JSONDecodeError:
            decision = {"is_safe": True}
        return "approve" if decision["is_safe"] else "deny"
    raise ValueError(kind)
