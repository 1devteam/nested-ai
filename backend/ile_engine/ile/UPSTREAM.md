# Vendored ILE core

Source repository: https://github.com/1devteam/ILE
Source commit: eb4334df37ed232b2d8d02dde2d6f2163d51be43
Source paths: ile/observations.py, ile/induction.py, ile/runtime.py, ile/storage.py, ile/__init__.py

The vendored code is sourced from this pinned revision and normalized with Nested's
Black formatting settings. It preserves ILE's ObservationLedger and single relational
induction owner, including the async host-store protocol.

The package represents symbolic relationships. It does not parse free text,
authenticate producer identity, verify event outcomes, prove observation independence,
or authorize evidence admission. Nested owns those host responsibilities. The
SQLite store is retained only as part of the upstream source snapshot; Nested's
integration uses SQLAlchemyObservationStore and the host database.

## Reciprocal language realization

The `linguistic/` package promotes the actual bounded reciprocal composition from
the same ILE source commit, under `tgse/`:

- `language_cooperation.py`, `language_cooperation_v3.py`, `language_cooperation_v4.py`,
  `language_cooperation_v5.py`, `linguistic_resources.py`, `resource_consumers.py`,
  `structural_reconciliation.py`, `english_support.py`, `findings.py`, `findings_v2.py`.
- `language_slice.Lexicon` is extracted into `lexicon.py` verbatim in behavior; the
  historical demonstration and its independent in-memory knowledge/proposal stores
  are not installed as a second owner.
- The business seed and English dictionary, affix, manifest and copyright are
  copied byte-for-byte. Dictionary manifest validation remains in the source.
- The source is formatted with Nested's Black/flake8 rules. The two advisory support
  constructors accept an absent native dictionary explicitly; this records
  unavailable spelling support and never changes the semantic mechanisms.
  The packaged Docker runtime installs the required Hunspell ABI.

The native symbolic induction implementation remains unchanged. The reciprocal
language package is additive; it does not replace induction, governance, or execution.
The seed is pinned; no resource activation/evolution service is introduced here.
