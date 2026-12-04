"""Source-derived admission model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "duplicate":
        return "distinct_generated_ids"
    if kind != "direct":
        raise ValueError(kind)
    if narrow and not data["available"]:
        return "refused_503_no_commit"
    if data.get("crash"):
        return "pending"
    if not data.get("dispatch"):
        return "failed" if narrow and data.get("db", True) else "pending"
    callback = {"SUCCESS": "COMPLETED", "REJECTED": "REJECTED",
                "ERROR": "FAILED", "FAILED": "FAILED"}[data["outcome"]]
    return ("failed_with_reason" if callback == "REJECTED" else callback.lower()) if narrow else callback
