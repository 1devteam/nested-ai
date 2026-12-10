"""Source-derived saga model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "saga":
        return "stop" if data.get("throws") else "advance"
    if kind == "saga_cancel":
        return "CANCELLED_unconditional_if_row_exists"
    raise ValueError(kind)
