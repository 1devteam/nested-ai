"""Source-derived workforce model; not application execution."""

def evaluate(kind, data, narrow):
    if kind == "dag":
        dispatched = {"predecessor"}
        return "dispatch" if "predecessor" in dispatched else "blocked"
    if kind == "forward_edge":
        known_indices = {0}
        return "preserve_or_reject_edge" if 1 in known_indices else "edge_dropped"
    if kind == "retry":
        return "new_mission_id_each_attempt"
    if kind == "budget":
        return "budget_argument_omitted"
    raise ValueError(kind)
