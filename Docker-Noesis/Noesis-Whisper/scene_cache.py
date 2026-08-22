"""Cache RAM des objets de scène Unity, tenu à jour par les événements que
NoesisVoice pousse sur le canal WebSocket existant (spawn/destroy/update —
jamais les deltas de position frame-à-frame). Remplace les appels HTTP
synchrones que noesis-mcp et noesis-whisper faisaient avant vers Unity pour
resolve_object/resolve_by_type/vocabulary/agents-idle : ces lectures ne
tapent plus jamais le REST Unity, elles lisent ce cache en mémoire.

Mono-thread (un seul event loop asyncio dans whisper_server.py) : pas besoin
de verrou, les mutations ci-dessous ne contiennent aucun `await`."""

from rapidfuzz import process

# Cutoff aligné sur celui utilisé côté Unity pour le même matching
# (FuzzySharp.Process.ExtractOne(query, displayNames, cutoff: 60)).
RESOLVE_CUTOFF = 60

_objects: dict[str, dict] = {}


def apply_event(event: dict) -> None:
    """Applique un événement reçu du canal WS Unity. Types : snapshot (dump
    complet, envoyé à la connexion et sur demande via request_snapshot),
    spawn/update (upsert d'un objet), destroy (retrait par id)."""
    etype = event.get("type")

    if etype == "snapshot":
        _objects.clear()
        for obj in event.get("objects") or []:
            _objects[obj["id"]] = obj
    elif etype in ("spawn", "update"):
        obj = event.get("obj")
        if obj and obj.get("id"):
            _objects[obj["id"]] = obj
    elif etype == "destroy":
        _objects.pop(event.get("id"), None)


def _to_resolved(obj: dict) -> dict:
    """Même forme que l'ancien ResolvedObjectDto Unity (/scene/resolve),
    pour ne rien changer côté noesis-mcp qui consomme ces clés."""
    return {
        "name": obj.get("displayName"),
        "id": obj.get("id"),
        "isMovable": obj.get("isMovable", False),
        "isInteractable": obj.get("isInteractable", False),
        "interactableComponents": obj.get("interactableComponents"),
        "currentArea": obj.get("currentArea"),
    }


def resolve(names: list[str]) -> list[dict | None]:
    """Fuzzy match par displayName, un résultat par nom demandé (None si
    aucun candidat au-dessus du cutoff) — même contrat que HandleResolve."""
    choices = {oid: (o.get("displayName") or "") for oid, o in _objects.items()}
    results = []
    for query in names:
        match = process.extractOne(query, choices, score_cutoff=RESOLVE_CUTOFF)
        results.append(_to_resolved(_objects[match[2]]) if match else None)
    return results


def resolve_by_type(type_name: str) -> list[dict]:
    return [
        _to_resolved(o) for o in _objects.values()
        if (o.get("type") or "").lower() == type_name.lower()
    ]


def idle_agent_names() -> list[str]:
    return [
        o["displayName"] for o in _objects.values()
        if o.get("isAgent") and o.get("agentState") == "Idle" and o.get("displayName")
    ]


def vocabulary_names() -> list[str]:
    return sorted({o["displayName"] for o in _objects.values() if o.get("displayName")})


# ---- Ensembles d'ids valides à l'instant T, utilisés par llm_client pour
# contraindre par enum les paramètres id* des tools qui agissent sur un objet
# déjà résolu (move_object, place_object_near — cf. _constrained_tool_spec).
# Jamais utilisés pour resolve_object/resolve_objects : leur entrée est du
# texte libre, contraindre casserait le fuzzy matching.

def idle_agent_ids() -> list[str]:
    return [
        o["id"] for o in _objects.values()
        if o.get("isAgent") and o.get("agentState") == "Idle"
    ]


def movable_object_ids() -> list[str]:
    return [o["id"] for o in _objects.values() if o.get("isMovable")]


def all_object_ids() -> list[str]:
    return [o["id"] for o in _objects.values()]


def is_idle_agent(object_id: str) -> bool:
    obj = _objects.get(object_id)
    return bool(obj and obj.get("isAgent") and obj.get("agentState") == "Idle")


def is_movable(object_id: str) -> bool:
    obj = _objects.get(object_id)
    return bool(obj and obj.get("isMovable"))


def exists(object_id: str) -> bool:
    return object_id in _objects
