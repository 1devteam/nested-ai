"""Source-derived state model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "cancel":
        return "running" if narrow else "RUNNING"
    if kind == "cancel_terminal":
        state = "completed" if narrow else "COMPLETED"
        return "reject_terminal_cancel" if state in {"completed", "failed"} else "cancel_allowed"
    raise ValueError(kind)
