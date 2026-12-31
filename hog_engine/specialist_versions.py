"""Audited (archive, reader) pairs for unchanged training and evaluation semantics."""

_JOURNAL = "fb5517b36a92f88ce06d8d7582c092b8e83d54178dcf112d46d50d9edc959097"
_ROTATION = "620b621345b918834e798c8279d62ce9f6bfc0ce711c37fd3acd93e88de97aae"
_FIXED = "dd3fb4c06b0245ce2aa81c356baec1ffbb4c7caf4a3404de807358b0c688c9c6"

_WARMUP_GATE = "0894911fd85bfd2b8117b21cb4110375771817e22ade759688cbe8e3afe20926"
_FIRST_STATS = "6f2435ee6eb5942485424600f9dc67bdfb63e7306e33e215f2caca20f6efeadb"

# Only passive telemetry changed in these two versions. Resume the gate
# policy of the archive, and keep evaluation journals version-specific.
ALWAYS_GATE = {_WARMUP_GATE, _FIRST_STATS}
_CURRENT = "b2f7ebd6ef50f27a9ab9a52f8cfde2e42cc0521e08876106fb9f91cad5d45ef2"
STYLE_COMPAT = {(_ROTATION, _JOURNAL), (_ROTATION, _WARMUP_GATE), (_JOURNAL, _WARMUP_GATE)}
STYLE_COMPAT.update((old, _CURRENT) for old in (_ROTATION, _JOURNAL, *ALWAYS_GATE))
FIXED_COMPAT = {(_FIXED, v) for v in (_ROTATION, _JOURNAL, _WARMUP_GATE, _CURRENT)}
EVALUATORS = {_WARMUP_GATE: _JOURNAL}
