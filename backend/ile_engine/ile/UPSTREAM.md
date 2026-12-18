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
