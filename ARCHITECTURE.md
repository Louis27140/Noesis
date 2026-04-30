# Noesis — Architecture

## Pipeline complet

```mermaid
flowchart LR
    User(["Utilisateur"])
    Whisper["Whisper STT"]
    LLM["LLM Mistral"]
    MCP["MCP Tools"]
    TTS["Kokoro TTS"]
    Scene["Scene 3D Unity"]

    User -->|"voix"| Whisper
    Whisper -->|"texte"| LLM
    LLM <-->|"tool calls"| MCP
    MCP -->|"REST"| Scene
    LLM -->|"reponse"| TTS
    TTS -->|"audio"| User
```

## Services Docker

| Service | Image | Port | Rôle |
|---------|-------|------|------|
| noesis-whisper | Python 3.12 | 9090 (WS) | Speech-to-text (Faster-Whisper FR) + LLM client |
| noesis-mcp | Python 3.12 | 8765 (SSE) | MCP server — bridge LLM ↔ Unity |
| noesis-ollama | ollama/ollama | 11434 | Inférence LLM locale (Mistral, Qwen3-VL) |
| noesis-kokoro | kokoro | 8880 | Text-to-speech FR (voix af_fr) |
| open-webui | open-webui | 3000 | Interface chat Ollama |

## Endpoints REST Unity (:8080)

| Méthode | Endpoint | Description |
|---------|----------|-------------|
| POST | `/scene/resolve` | Fuzzy match objet par nom |
| POST | `/scene/resolve-type` | Objets par type |
| GET | `/scene/agents/idle` | Agents disponibles |
| GET | `/scene/screenshot` | Capture JPEG 960×540 |
| GET | `/scene/vocabulary` | Tous les displayNames |
| POST | `/interact` | Déclencher une interaction |
| POST | `/object/move` | Poser un objet sur une surface |
| POST | `/object/place-near` | Poser au sol près d'un ancre (8 directions) |
| POST | `/agent/thinking` | Activer/désactiver animation "thinking" |

## MCP Tools (LLM → Unity)

| Tool | Description |
|------|-------------|
| `resolve_object(name)` | Résoudre un objet par nom (fuzzy match) |
| `resolve_by_type(type)` | Lister les objets d'un type |
| `interact(actions)` | Interagir avec un ou plusieurs objets |
| `move_object(agent, obj, target)` | Poser un objet sur une surface |
| `place_object_near(agent, obj, anchor, direction, distance)` | Poser au sol près d'un ancre |

## Machine à états — NoesisAgent

```
Idle → WalkToObject → PickUp → WalkToTarget → Place → Idle
                                             ↘ Failed
```

## Composants Unity clés

| Composant | Rôle |
|-----------|------|
| `NoesisObject` | Base de tous les objets de scène (id, displayName, type, area) |
| `NoesisAgent` | Agent IA avec NavMesh + machine à états |
| `NoesisMovable` | Rend un objet déplaçable par un agent |
| `NoesisInteractable` | Définit les interactions possibles + état courant |
| `NoesisArea` | Zone trigger — assigne `currentArea` aux objets |
| `NoesisRegistry` | Suivi temps réel des objets proches + directions relatives |
| `NoesisVoice` | Client WebSocket → Whisper + lecture audio TTS |
| `NoesisServer` | Serveur HTTP :8080 avec routeur |
