"""Force: what a sentence commits the system or the reader to (SPEC.md 6.2).

The rows of the table in SPEC.md are tried in order, and the first one that applies decides.
The rows for steps, for `assuming` clauses and for `Allow` and `Require` come with their forms.
"""

from __future__ import annotations

from vse import grammar

OBLIGATION, PROHIBITION, PERMISSION = "obligation", "prohibition", "permission"
DEFINITION, DECLARATION, SCOPE = "definition", "declaration", "scope"

MODALS = {"must": OBLIGATION, "must not": PROHIBITION, "may": PERMISSION}
STATE_KINDS = ("Invariant", "Termination", "Concurrency")  # every reachable state
LATER = {"Liveness": "M4"}  # its meaning needs `eventually` and the assumptions


def force(tree: grammar.Tree, kind: str | None) -> str | None:
    """The force of a sentence in a block of this kind. None when a later milestone decides it.

    `kind` is that of the nearest block with a name, and None outside any block.
    """
    if isinstance(tree, grammar.IsolationSentence):
        return PROHIBITION  # `must not increase`
    if isinstance(tree, grammar.Limiting):
        return OBLIGATION  # the others have `must`, and the limit contains any `not`
    if isinstance(tree, grammar.RelationSentence) and tree.modality is not None:
        return MODALS[tree.modality]
    if isinstance(tree, grammar.DefinitionSentence):
        return DEFINITION
    if isinstance(tree, grammar.ScopeSentence):
        return SCOPE
    if kind in STATE_KINDS:
        return OBLIGATION
    if kind in LATER:
        return None
    return DECLARATION
