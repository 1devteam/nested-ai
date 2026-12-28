"""Deterministic relational induction over ILE's interconnected observations."""

from __future__ import annotations

from dataclasses import dataclass, field
import json

from .observations import Observation, ObservationLedger


@dataclass(frozen=True, order=True)
class Relation:
    """A symbolic relation path between two observed entities."""

    subject: str
    path: tuple[str, ...]
    object: str

    @property
    def predicate(self) -> str:
        """Stable, unambiguous representation suitable for utilization records."""
        return json.dumps(self.path, ensure_ascii=True, separators=(",", ":"))


@dataclass(frozen=True)
class InductionPolicy:
    """Explicit work, hypothesis, depth, and reinforcement limits."""

    max_depth: int = 3
    max_hypotheses: int = 2048
    recursive_min_evidence_groups: int = 2
    recursive_min_contexts: int = 2
    recursive_min_origins: int = 2
    recursive_min_utilizations: int = 1
    max_rule_work: int = 250_000
    max_induction_work: int = 2_000_000

    def __post_init__(self) -> None:
        if not 1 <= self.max_depth <= 8 or not 1 <= self.max_hypotheses <= 8192:
            raise ValueError("invalid induction resource bounds")
        if type(self.max_rule_work) is not int or not 1 <= self.max_rule_work <= 10_000_000:
            raise ValueError("invalid rule discovery work bound")
        if (
            type(self.max_induction_work) is not int
            or not 1 <= self.max_induction_work <= 50_000_000
        ):
            raise ValueError("invalid total induction work bound")
        if (
            min(
                self.recursive_min_evidence_groups,
                self.recursive_min_contexts,
                self.recursive_min_origins,
                self.recursive_min_utilizations,
            )
            < 0
        ):
            raise ValueError("reinforcement limits must be nonnegative")


@dataclass(frozen=True)
class SupportProfile:
    """Separate evidence dimensions; no opaque scalar confidence is implied."""

    evidence_groups: tuple[str, ...]
    contexts: tuple[str, ...]
    origins: tuple[str, ...]
    successful_utilization_groups: tuple[str, ...]


@dataclass(frozen=True)
class Hypothesis:
    relation: Relation
    depth: int
    dependencies: tuple[str, ...]
    support: SupportProfile


@dataclass(frozen=True)
class RelationRule:
    """A relation-path pattern acquired from repeated paired observations."""

    source_path: tuple[str, ...]
    result_predicate: str
    support: SupportProfile
    dependencies: tuple[str, ...]


@dataclass(frozen=True)
class InductionResult:
    """Active derived relations plus exact contradictions and blocked claims."""

    hypotheses: tuple[Hypothesis, ...]
    contradicted: tuple[Relation, ...]
    truncated: bool
    rules: tuple[RelationRule, ...] = ()
    work_used: int = field(default=0, compare=False)

    def find(self, relation: Relation) -> Hypothesis | None:
        return next((item for item in self.hypotheses if item.relation == relation), None)


class _InductionWorkExhausted(Exception):
    """The per-call work budget ended before a complete phase could finish."""


class _WorkBudget:
    """Count deterministic logical work across one complete induction call."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = 0

    def charge(self, units: int = 1) -> None:
        if units < 0:
            raise ValueError("work charge must be nonnegative")
        if units > self.limit - self.used:
            self.used = self.limit
            raise _InductionWorkExhausted
        self.used += units


class _SupportIndex:
    """Index active evidence once so support evaluation stays inside the budget."""

    def __init__(self, active: tuple[Observation, ...], budget: _WorkBudget) -> None:
        self.by_identity: dict[str, Observation] = {}
        self.successful_uses: dict[tuple[str, str, str], list[Observation]] = {}
        for row in active:
            budget.charge()
            self.by_identity[row.identity] = row
            if row.kind == "utilization" and row.outcome == "success":
                key = (row.subject, row.relationship, row.object)
                self.successful_uses.setdefault(key, []).append(row)

    def use_rows(
        self,
        relation: Relation,
        lineage: tuple[str, ...] | set[str],
        budget: _WorkBudget,
    ) -> list[Observation]:
        # Binding requires evidence used by this parent, not merely the same label.
        budget.charge(len(lineage))
        bound = set(lineage)
        rows = []
        key = (relation.subject, relation.predicate, relation.object)
        for row in self.successful_uses.get(key, ()):
            budget.charge(1 + len(row.dependencies))
            if row.dependencies and all(
                d in bound and d in self.by_identity for d in row.dependencies
            ):
                rows.append(row)
        return rows

    def profile(
        self, relation: Relation, lineage: tuple[str, ...], budget: _WorkBudget
    ) -> SupportProfile:
        groups: set[str] = set()
        contexts: set[str] = set()
        origins: set[str] = set()
        for identity in lineage:
            budget.charge()
            row = self.by_identity.get(identity)
            if row is None:
                continue
            if row.kind == "relation":
                groups.add(row.evidence_group)
                budget.charge(len(row.context) + 1)
                contexts.update(row.context)
                origins.add(row.origin)
        uses = {row.evidence_group for row in self.use_rows(relation, lineage, budget)}
        budget.charge(len(uses) + len(groups) + len(contexts) + len(origins) + 1)
        return SupportProfile(
            tuple(sorted(groups)),
            tuple(sorted(contexts)),
            tuple(sorted(origins)),
            tuple(sorted(uses)),
        )


class _RuleWorkExhausted(Exception):
    """Incomplete discovery cannot establish a rule."""


def _learn_relation_rules(
    active: tuple[Observation, ...],
    blocked: set[Relation],
    policy: InductionPolicy,
    budget: _WorkBudget,
    candidate_export=None,
    *,
    candidate_path_predicates=None,
    candidate_only=False,
) -> tuple[RelationRule, ...]:
    """Find repeated same-endpoint path/label pairs within evidence groups.

    Each evidence group is evaluated separately, so edges from unrelated
    episodes cannot be combined into a training example. Multiple observer
    reports in one group contribute provenance but only one support group.
    """
    remaining = policy.max_rule_work

    def charge(units: int = 1) -> None:
        nonlocal remaining
        if units > remaining:
            raise _RuleWorkExhausted
        budget.charge(units)
        remaining -= units

    grouped: dict[str, list[Observation]] = {}
    for row in active:
        charge()
        if row.kind == "relation" and row.polarity == "supports":
            direct = Relation(row.subject, (row.relationship,), row.object)
            if direct not in blocked:
                grouped.setdefault(row.evidence_group, []).append(row)

    # A rule candidate records one contribution per evidence group.
    candidates: dict[tuple[tuple[str, ...], str], dict[str, set[str]]] = {}
    outputs_by_path: dict[tuple[str, ...], set[str]] = {}
    charge(len(grouped) * max(1, len(grouped).bit_length()))
    for group, rows in sorted(grouped.items()):
        direct_rows: dict[Relation, list[Observation]] = {}
        for row in rows:
            charge()
            relation = Relation(row.subject, (row.relationship,), row.object)
            direct_rows.setdefault(relation, []).append(row)
        outgoing: dict[str, list[Relation]] = {}
        endpoints: dict[tuple[str, str], list[Relation]] = {}
        charge(len(direct_rows) * max(1, len(direct_rows).bit_length()))
        for relation in sorted(direct_rows):
            charge()
            if candidate_path_predicates is None or relation.path[0] in candidate_path_predicates:
                outgoing.setdefault(relation.subject, []).append(relation)
            endpoints.setdefault((relation.subject, relation.object), []).append(relation)

        for source in sorted(outgoing):

            def visit(
                current: str,
                path: tuple[str, ...],
                used: frozenset[str],
                path_relations: tuple[Relation, ...],
            ) -> None:
                charge()
                if len(path) >= 2:
                    for alias in endpoints.get((source, current), ()):
                        charge()
                        if alias.path[0] in path:
                            continue
                        rule_key = (path, alias.path[0])
                        outputs_by_path.setdefault(path, set()).add(alias.path[0])
                        contribution = candidates.setdefault(rule_key, {}).setdefault(group, set())
                        charge(
                            sum(len(direct_rows[relation]) for relation in path_relations)
                            + len(direct_rows[alias])
                        )
                        evidence_rows = [
                            row for relation in path_relations for row in direct_rows[relation]
                        ]
                        evidence_rows.extend(direct_rows[alias])
                        contribution.update(row.identity for row in evidence_rows)

                if len(path) >= policy.max_depth + 1:
                    return
                for relation in outgoing.get(current, ()):
                    charge()
                    if relation.object in used:
                        continue
                    next_path = path + relation.path
                    visit(
                        relation.object,
                        next_path,
                        used | {relation.object},
                        path_relations + (relation,),
                    )

            visit(source, (), frozenset({source}), ())

    # Expose only unqualified structural candidates for a rebuildable
    # evidence index; the ordinary rule qualification below stays unchanged.
    if candidate_export is not None:
        candidate_export(candidates)
    if candidate_only:
        # Passive candidate collection for the index only; never qualifies a rule.
        return ()
    charge(len(candidates) * max(1, len(candidates).bit_length()))
    learned: list[RelationRule] = []
    ambiguous_paths = {path for path, outputs in outputs_by_path.items() if len(outputs) > 1}
    by_identity = {row.identity: row for row in active}
    for (path, output), contributions in sorted(candidates.items()):
        charge(1 + sum(len(ids) for ids in contributions.values()))
        if path in ambiguous_paths or len(contributions) < policy.recursive_min_evidence_groups:
            continue
        dependency_count = sum(len(ids) for ids in contributions.values())
        charge(dependency_count * max(1, dependency_count.bit_length()))
        dependencies = tuple(
            sorted({identity for ids in contributions.values() for identity in ids})
        )
        charge(len(dependencies))
        rows = [by_identity[identity] for identity in dependencies]
        groups = tuple(sorted(contributions))
        charge(len(rows) + len(contributions))
        contexts = tuple(sorted({tag for row in rows for tag in row.context}))
        origins = tuple(sorted({row.origin for row in rows}))
        if (
            len(contexts) < policy.recursive_min_contexts
            or len(origins) < policy.recursive_min_origins
        ):
            continue
        learned.append(
            RelationRule(
                path,
                output,
                SupportProfile(groups, contexts, origins, ()),
                dependencies,
            )
        )
    return tuple(learned)


def induce_relations(
    ledger: ObservationLedger,
    policy: InductionPolicy = InductionPolicy(),
    *,
    focus: Relation | None = None,
) -> InductionResult:
    """Compose directly observed relations into bounded, replayable hypotheses.

    A repeated mechanism report within one evidence group contributes one support
    unit. Opposing direct evidence blocks the exact relation; recomputation from
    the ledger naturally withdraws only hypotheses whose lineage used it.
    """
    budget = _WorkBudget(policy.max_induction_work)
    safe_hypotheses: dict[Relation, Hypothesis] = {}
    safe_support: dict[Relation, SupportProfile] = {}
    contradicted: tuple[Relation, ...] = ()
    blocked: set[Relation] = set()
    rules: tuple[RelationRule, ...] = ()
    truncated = False

    # Finish direct evidence normalization and all direct support profiles
    # before doing optional discovery/composition. If this bounded input phase
    # cannot complete, abstain rather than return an incomplete direct ledger.
    try:
        budget.charge(len(ledger.observations))
        all_active = ledger.active()
        # The ledger is chronological and dependencies point strictly backward.
        # An explicitly withdrawn source cannot support a dependent observation.
        # Preserve the immutable history; scope this closure to induction only.
        if ledger.withdrawn:
            eligible_dependencies: set[str] = set()
            retained: list[Observation] = []
            for row in all_active:
                budget.charge(1 + len(row.dependencies))
                if all(ref in eligible_dependencies for ref in row.dependencies):
                    retained.append(row)
                    eligible_dependencies.add(row.identity)
            all_active = tuple(retained)
        invalidated: set[str] = set()
        for row in all_active:
            budget.charge(1 + len(row.contradictions))
            invalidated.update(row.contradictions)
        active_rows: list[Observation] = []
        for row in all_active:
            budget.charge()
            if row.identity not in invalidated:
                active_rows.append(row)
        active = tuple(active_rows)

        facts: dict[Relation, set[str]] = {}
        polarity: dict[Relation, set[str]] = {}
        for row in active:
            budget.charge()
            if row.kind != "relation":
                continue
            relation = Relation(row.subject, (row.relationship,), row.object)
            polarity.setdefault(relation, set()).add(row.polarity)
            if row.polarity in ("supports", "refutes"):
                facts.setdefault(relation, set()).add(row.identity)

        blocked = {
            relation
            for relation, signs in polarity.items()
            if "supports" in signs and "refutes" in signs
        }
        blocked.update(relation for relation, signs in polarity.items() if "refutes" in signs)
        facts = {relation: ids for relation, ids in facts.items() if relation not in blocked}
        # Composition and learned aliases preserve directed reachability.
        # A path between the requested endpoints can only use edges on a
        # directed walk from the subject to the object. Retain this conservative
        # corridor; do not trim global rule discovery, contradiction processing
        # or provenance, since a disconnected example may teach/refute a rule.
        if focus is not None:
            corridor_outgoing: dict[str, set[str]] = {}
            corridor_incoming: dict[str, set[str]] = {}
            for relation in facts:
                budget.charge(3)
                corridor_outgoing.setdefault(relation.subject, set()).add(relation.object)
                corridor_incoming.setdefault(relation.object, set()).add(relation.subject)

            def reachable(start, adjacency):
                visited = {start}
                pending = [start]
                while pending:
                    node = pending.pop()
                    neighbors = adjacency.get(node, ())
                    budget.charge(1 + len(neighbors))
                    for neighbor in neighbors:
                        if neighbor not in visited:
                            visited.add(neighbor)
                            pending.append(neighbor)
                return visited

            forward = reachable(focus.subject, corridor_outgoing)
            backward = reachable(focus.object, corridor_incoming)
            budget.charge(len(facts))
            facts = {
                r: ids for r, ids in facts.items() if r.subject in forward and r.object in backward
            }
        # A resource limit is an incomplete answer, not contradicted knowledge.
        if len(facts) > policy.max_hypotheses:
            return InductionResult((), (), True, (), budget.used)

        contradicted_set = set(blocked)
        for row in all_active:
            budget.charge()
            if row.kind == "relation" and row.identity in invalidated:
                contradicted_set.add(Relation(row.subject, (row.relationship,), row.object))
        budget.charge(len(contradicted_set) * max(1, len(contradicted_set).bit_length()))
        contradicted = tuple(sorted(contradicted_set))

        support_index = _SupportIndex(active, budget)
        budget.charge(len(facts) * max(1, len(facts).bit_length()))
        ordered_facts = sorted(facts.items())
        direct_hypotheses: dict[Relation, Hypothesis] = {}
        direct_support: dict[Relation, SupportProfile] = {}
        for relation, identities in ordered_facts:
            lineage = tuple(sorted(identities))
            budget.charge(len(lineage) + 1)
            profile = support_index.profile(relation, lineage, budget)
            direct_hypotheses[relation] = Hypothesis(relation, 0, lineage, profile)
            direct_support[relation] = profile
        # This becomes the preservation baseline for every later cutoff.
        safe_hypotheses = direct_hypotheses
        safe_support = direct_support
        relations = {
            relation: set(hypothesis.dependencies)
            for relation, hypothesis in direct_hypotheses.items()
        }
        depths = {relation: 0 for relation in relations}
    except _InductionWorkExhausted:
        return InductionResult(tuple(safe_hypotheses.values()), contradicted, True, (), budget.used)

    discovery_incomplete = False
    try:
        rules = _learn_relation_rules(active, blocked, policy, budget)
    except _RuleWorkExhausted:
        # Incomplete evidence cannot authorize a new rule. Independent path
        # composition remains valid and does not lose its direct baseline.
        rules = ()
        discovery_incomplete = True
        truncated = True
    except _InductionWorkExhausted:
        rules = ()
        discovery_incomplete = True
        truncated = True

    # Every composition round is staged. Its derived results become visible
    # only after the whole candidate batch has complete lineage and support.
    if not discovery_incomplete or budget.used < budget.limit:
        try:
            for _ in range(policy.max_depth):
                additions: dict[Relation, tuple[set[str], int]] = {}
                outgoing: dict[str, list[Relation]] = {}
                for relation in relations:
                    budget.charge()
                    outgoing.setdefault(relation.subject, []).append(relation)

                cap_reached = False
                for left, left_ids in tuple(relations.items()):
                    budget.charge()
                    for right in outgoing.get(left.object, ()):
                        budget.charge()
                        right_ids = relations[right]
                        depth = max(depths[left], depths[right]) + 1
                        if depth > policy.max_depth:
                            continue
                        # Reuse requires complete support already committed in
                        # an earlier phase or composition round.
                        recursive_parents = [
                            parent for parent in (left, right) if depths[parent] > 0
                        ]
                        eligible = True
                        for parent in recursive_parents:
                            profile = safe_support[parent]
                            eligible &= (
                                len(profile.evidence_groups) >= policy.recursive_min_evidence_groups
                                and len(profile.contexts) >= policy.recursive_min_contexts
                                and len(profile.origins) >= policy.recursive_min_origins
                                and len(profile.successful_utilization_groups)
                                >= policy.recursive_min_utilizations
                            )
                        if not eligible:
                            continue
                        candidate = Relation(left.subject, left.path + right.path, right.object)
                        if candidate in blocked or candidate in relations:
                            continue
                        if candidate not in additions:
                            additions[candidate] = (set(), depth)
                            if len(relations) + len(additions) >= policy.max_hypotheses:
                                truncated = True
                                cap_reached = True
                        budget.charge(len(left_ids) + len(right_ids) + len(candidate.path) + 1)
                        additions[candidate][0].update(left_ids)
                        additions[candidate][0].update(right_ids)
                        for parent in recursive_parents:
                            # Retain the actual observations that justified reuse.
                            for use in support_index.use_rows(parent, relations[parent], budget):
                                additions[candidate][0].add(use.identity)
                        if cap_reached:
                            break
                    if cap_reached:
                        break
                if not additions:
                    break

                pending: list[tuple[Relation, set[str], int, SupportProfile]] = []
                budget.charge(len(additions) * max(1, len(additions).bit_length()))
                for relation, (identities, depth) in sorted(additions.items()):
                    lineage = tuple(sorted(identities))
                    budget.charge(len(lineage) + 1)
                    profile = support_index.profile(relation, lineage, budget)
                    pending.append((relation, identities, depth, profile))
                for relation, identities, depth, profile in pending:
                    relations[relation] = identities
                    depths[relation] = depth
                    safe_support[relation] = profile
                    safe_hypotheses[relation] = Hypothesis(
                        relation, depth, tuple(sorted(identities)), profile
                    )

                # Rule outputs are staged separately so a budget cutoff cannot
                # leave partially updated lineage on an existing hypothesis.
                rule_updates: dict[Relation, tuple[set[str], int]] = {}
                cap_reached = False
                new_rule_relations = 0
                for rule in rules:
                    budget.charge()
                    for source, source_ids in tuple(relations.items()):
                        budget.charge()
                        if len(source.path) < 2 or source.path != rule.source_path:
                            continue
                        candidate = Relation(
                            source.subject, (rule.result_predicate,), source.object
                        )
                        if candidate in blocked:
                            continue
                        if candidate in rule_updates:
                            rule_lineage, depth = rule_updates[candidate]
                        elif candidate in relations:
                            rule_lineage, depth = (
                                set(relations[candidate]),
                                depths[candidate],
                            )
                        else:
                            rule_lineage, depth = set(), depths[source]
                            new_rule_relations += 1
                        if (
                            candidate not in relations
                            and len(relations) + new_rule_relations >= policy.max_hypotheses
                        ):
                            truncated = True
                            cap_reached = True
                            break
                        budget.charge(len(source_ids) + len(rule.dependencies) + 1)
                        rule_lineage.update(source_ids)
                        rule_lineage.update(rule.dependencies)
                        rule_updates[candidate] = (rule_lineage, depth)
                    if cap_reached:
                        break

                pending_rules: list[tuple[Relation, set[str], int, SupportProfile]] = []
                budget.charge(len(rule_updates) * max(1, len(rule_updates).bit_length()))
                for relation, (identities, depth) in sorted(rule_updates.items()):
                    lineage = tuple(sorted(identities))
                    budget.charge(len(lineage) + 1)
                    profile = support_index.profile(relation, lineage, budget)
                    pending_rules.append((relation, identities, depth, profile))
                for relation, identities, depth, profile in pending_rules:
                    relations[relation] = identities
                    depths[relation] = depth
                    safe_support[relation] = profile
                    safe_hypotheses[relation] = Hypothesis(
                        relation, depth, tuple(sorted(identities)), profile
                    )
                if truncated:
                    break
        except _InductionWorkExhausted:
            # Keep the previous complete stage; discard the current pending
            # batch and expose the work cutoff explicitly.
            truncated = True

    return InductionResult(
        tuple(safe_hypotheses.values()),
        contradicted,
        truncated or discovery_incomplete,
        rules,
        budget.used,
    )
