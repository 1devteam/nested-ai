# Nested ILE integration: durable observation foundation

This change vendors ILE at commit `eb4334df37ed232b2d8d02dde2d6f2163d51be43` and adapts its existing
observation ledger and induction runtime to Nested's SQLAlchemy database.

## Included behavior

- Observation and withdrawal rows are tenant-scoped in the existing Nested database.
- Each store instance is bound to one tenant identifier; all loads and writes filter
  by that identifier.
- Frames are validated by ILE and persisted in one transaction.
- Evidence history is append-only; corrections add withdrawal markers and induction
  is recomputed from the retained history.
- The same ILE induction function remains the only authority that derives relations.

## Current boundary

This is the durable ILE observation and induction foundation inside Nested. It is
not yet connected to a Nested mission, task, consumer, or collective operation.
The traced runtime does not currently provide an independently verified effect
receipt suitable for positive learning. Mission status, generated result text, and
caller-submitted feedback therefore do not enter this store.

The vendored ILE model is symbolic. It does not parse free text. Producer identity,
event authenticity, evidence validity, and authorization to admit observations must
be supplied by a future host-owned integration seam. The tenant identifier must
come from Nested's authenticated host context; the adapter itself is not an
authentication boundary.

## Qualification

The unit tests exercise relational composition through ILE's existing induction
owner, persistence after reopening the store, tenant isolation, append-only
withdrawal correction, and atomic rejection of invalid frames. CI must pass before
this foundation is treated as qualified. No production learning loop is claimed.
