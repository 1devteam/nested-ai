"""Source-derived execution model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "swarm":
        # Source filters exceptions then returns SUCCESS unconditionally.
        return "SUCCESS"
    if kind == "event":
        return "success_without_event"
    raise ValueError(kind)
