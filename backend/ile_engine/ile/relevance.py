"""Transient R27 structural relevance selection over canonical ILE evidence.

The index is advisory and rebuilt from the exact current ledger. It never
qualifies rules or caches conclusions. Preserve the complete host ledger for
legacy consumers. This stage reduces the focus calculation, not the SQL
snapshot or durable capacity limit.
"""

import collections
from .observations import ObservationLedger
from .induction import (
    _learn_relation_rules,
    _WorkBudget,
    InductionPolicy,
    induce_relations,
    _RuleWorkExhausted,
    _InductionWorkExhausted,
)


class Index:
    def __init__(self, meta, support_groups, withdrawn):
        self.meta = meta
        self.support_groups = support_groups
        self.withdrawn = tuple(withdrawn)
        self.group_predicates = {
            g: frozenset(r.relationship for r in rows) for g, rows in support_groups.items()
        }
        self.candidate_work = 0
        self.groups = collections.defaultdict(set)
        self.triples = collections.defaultdict(set)
        self.endpoint = collections.defaultdict(list)
        self.out = collections.defaultdict(set)
        self.inc = collections.defaultdict(set)
        self.invalidators = collections.defaultdict(set)
        self.uses = []
        for id, m in meta.items():
            self.groups[m["g"]].add(id)
            if m["k"] == "relation":
                self.triples[(m["s"], m["r"], m["o"])].add(id)
                self.out[m["s"]].add(m["o"])
                self.inc[m["o"]].add(m["s"])
                self.endpoint[m["s"], m["o"]].append(id)
            else:
                self.uses.append(id)
            for target in m["c"]:
                self.invalidators[target].add(id)

    @classmethod
    def build(cls, rows, withdrawn):
        groups = collections.defaultdict(list)
        meta = {}
        known = set()
        for pos, r in enumerate(rows):
            assert r.identity not in known and set(r.dependencies + r.contradictions) <= known
            known.add(r.identity)
            # Only structural metadata, not the outcome or raw evidence payload.
            m = {
                "i": pos,
                "g": r.evidence_group,
                "s": r.subject,
                "r": r.relationship,
                "o": r.object,
                "k": r.kind,
                "d": list(r.dependencies),
                "c": list(r.contradictions),
            }
            meta[r.identity] = m
            if r.kind == "relation" and r.polarity == "supports":
                groups[r.evidence_group].append(r)
        assert set(withdrawn) <= known
        # Do not explore every group before knowing which predicates can
        # participate in a focused conclusion. The metadata is historical and
        # deliberately overinclusive; it never establishes a rule or fact.
        return cls(meta, groups, withdrawn), 0

    @staticmethod
    def reach(start, adj):
        seen = {start}
        q = [start]
        while q:
            for n in adj.get(q.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    q.append(n)
        return seen

    def select(self, subject, obj):
        corridor = self.reach(subject, self.out) & self.reach(obj, self.inc)
        ids = set()
        predicates = set()
        for s in corridor:
            for o in self.out.get(s, ()):
                if o not in corridor:
                    continue
                for id in self.endpoint[s, o]:
                    ids.add(id)
                    predicates.add(self.meta[id]["r"])
        # All possible path labels start on the directed corridor. Rules
        # preserve endpoints, so an alias can only become useful after every
        # predicate of its source path is potentially reachable. Collect
        # candidates lazily to a fixed point; inspecting a dense unrelated
        # graph cannot exhaust a proof's rule budget. A group may contain
        # other dense facts: select only exact candidate contributions,
        # including every competing alias, not the whole evidence group.
        budget = _WorkBudget(2_000_000)
        examined = {}
        used = set()
        changed = True
        while changed:
            changed = False
            for group, records in self.support_groups.items():
                labels = self.group_predicates[group]
                enabled = frozenset(labels.intersection(predicates))
                if (
                    not enabled
                    or len(labels) < 2
                    or len(records) < 3
                    or examined.get(group) == enabled
                ):
                    continue
                examined[group] = enabled

                def capture(candidates):
                    nonlocal changed
                    for (path, alias), by_group in candidates.items():
                        # The collector traverses only enabled path edges
                        # but observes all same-endpoint aliases.
                        if not set(path) <= enabled:
                            raise AssertionError("candidate escaped focused predicate set")
                        used.add((path, alias, group))
                        for contribution in by_group.values():
                            ids.update(contribution)
                        if alias not in predicates:
                            predicates.add(alias)
                            changed = True

                _learn_relation_rules(
                    tuple(records),
                    set(),
                    InductionPolicy(),
                    budget,
                    candidate_export=capture,
                    candidate_path_predicates=enabled,
                    candidate_only=True,
                )
        self.candidate_work += budget.used
        for id in self.uses:
            m = self.meta[id]
            if m["s"] in corridor and m["o"] in corridor:
                ids.add(id)
        return self.closure(ids), used

    def closure(self, ids):
        ids = set(ids)
        # Expand exact support/refutation equality and invalidation/lineage
        # closure. Include all historical invalidators; induction decides
        # which are active and which claims are blocked.
        q = list(ids)
        while q:
            id = q.pop()
            m = self.meta[id]
            add = set(m["d"] + m["c"]) | self.invalidators.get(id, set())
            if m["k"] == "relation":
                add |= self.triples[(m["s"], m["r"], m["o"])]
            for k in add - ids:
                ids.add(k)
                q.append(k)
        return ids


def focused_induction(ledger, focus, policy=InductionPolicy()):
    """Use a complete, conservative projection, otherwise canonical fallback."""
    if focus is None:
        return induce_relations(ledger, policy), len(ledger.observations)
    # Index candidate discovery is pinned to the native default behavior;
    # policies with different depth/bounds retain the original exact path.
    if policy != InductionPolicy():
        return induce_relations(ledger, policy, focus=focus), len(ledger.observations)
    try:
        index, _ = Index.build(ledger.observations, ledger.withdrawn)
        ids, _ = index.select(focus.subject, focus.object)
        selected = ObservationLedger(
            tuple(r for r in ledger.observations if r.identity in ids),
            tuple(w for w in ledger.withdrawn if w in ids),
        )
        projected = ObservationLedger.replay(selected.encode())
    except (ValueError, AssertionError, RuntimeError, _RuleWorkExhausted, _InductionWorkExhausted):
        # An incomplete relevance instrument is never itself a decision.
        return induce_relations(ledger, policy, focus=focus), len(ledger.observations)
    return induce_relations(projected, policy, focus=focus), len(projected.observations)
