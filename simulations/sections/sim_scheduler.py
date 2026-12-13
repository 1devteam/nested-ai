"""Source-derived scheduler model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "scheduler_identity":
        return "generated_id_no_row_in_trigger"
    if kind == "scheduler":
        # Source writes success regardless of returned outcome.
        return "success"
    raise ValueError(kind)
