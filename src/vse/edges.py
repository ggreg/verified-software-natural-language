"""The graph of the edges of a model (SPEC.md section 8, issue #83).

A load is what one kind of operation does to one entity, such as the calls to a service. An
edge adds to one load. It starts at the requests of a workload, or at the members of another
load: `Each "Shard" call reads "IndexStore" once.`
"""

from __future__ import annotations

from dataclasses import dataclass

from vse.model import ABOVE, Edge, Load, Model


@dataclass(frozen=True)
class Link:
    """An edge with the IDs that its model, or the model of a profile, gives to everything."""

    id: str
    prefix: str
    edge: Edge
    load: Load
    follows: Load | None


def links(model: Model) -> list[Link]:
    """The edges of a model, those of its specification first."""

    def known(prefix: str, load: Load | None) -> Load | None:
        if load is None or load[0].startswith(ABOVE):
            return load
        return prefix + load[0], load[1]

    return [
        Link(prefix + edge.id, prefix, edge, known(prefix, edge.load), known(prefix, edge.follows))
        for part, prefix in ((model.specification, ABOVE), (model, ""))
        if part is not None
        for edge in part.edges
    ]


def ordered(found: list[Link]) -> tuple[list[Load], list[Link]]:
    """Each load after the ones that cause it, and the edges of one cycle if there is any."""
    into: dict[Load, list[Link]] = {}
    for link in found:
        into.setdefault(link.load, []).append(link)
    waits = {
        load: {link.follows for link in several if link.follows in into}
        for load, several in into.items()
    }
    users: dict[Load, list[Load]] = {}
    for load, causes in waits.items():
        for cause in causes:
            users.setdefault(cause, []).append(load)
    ready = [load for load in into if not waits[load]]
    out: list[Load] = []
    while ready:
        load = ready.pop()
        out.append(load)
        for user in users.get(load, ()):
            waits[user].discard(load)
            if not waits[user]:
                ready.append(user)
    left = [load for load in into if waits[load]]
    if not left:
        return out, []
    # Every load that is left waits for another one that is left, so this walk comes back.
    path: dict[Load, Link] = {}
    here = left[0]
    while here not in path:
        path[here] = next(link for link in into[here] if link.follows in waits[here])
        here = path[here].follows
    cycle = list(path.values())
    return out, cycle[list(path).index(here) :]
