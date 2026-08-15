# Noesis

Noesis est un environnement 3D (Unity) peuplé d'agents IA que l'on pilote **à la voix, en français**. L'utilisateur parle, un pipeline vocal + LLM comprend la demande, décide des actions via des outils (MCP), les exécute dans la scène Unity (déplacer un objet, allumer une lampe, faire marcher un agent...), puis répond à voix haute.

> Vue détaillée des composants et endpoints : voir [ARCHITECTURE.md](ARCHITECTURE.md).

## Comment ça marche

```mermaid
flowchart TD
    User(["Utilisateur"])
    Whisper["Whisper STT"]
    LLM["LLM (Mistral / Ollama)"]
    MCP["MCP Server"]
    Scene["Scène Unity"]
    TTS["Kokoro TTS"]

    User -->|"voix"| Whisper
    Whisper -->|"texte"| LLM
    LLM <-->|"tool calls"| MCP
    MCP -->|"REST"| Scene
    LLM -->|"réponse"| TTS
    TTS -->|"audio"| User
```

1. **Whisper** transcrit la voix de l'utilisateur (français), en s'aidant du vocabulaire courant de la scène (noms d'objets récupérés via Unity) pour améliorer la reconnaissance.
2. Le texte transcrit est envoyé à un **LLM** (Mistral en local via Ollama, ou un fournisseur distant configurable) avec un prompt système qui l'oblige à agir **exclusivement via des tools** — jamais de réponse « inventée » sur l'état de la scène.
3. Le LLM appelle des **tools MCP** (`resolve_object`, `interact`, `move_object`, `place_object_near`, ...) qui traduisent l'intention en requêtes REST vers le serveur HTTP embarqué dans Unity (`:8080`).
4. Unity exécute l'action (un agent marche vers un objet, le ramasse, le pose, une lumière s'allume...) via une machine à états (`Idle → WalkToObject → PickUp → WalkToTarget → Place`).
5. La réponse textuelle du LLM est convertie en audio par **Kokoro TTS** (voix française) et rejouée côté utilisateur.

## Structure du dépôt

| Dossier | Contenu |
|---|---|
| `Assets/Scripts/Noesis/` | Scripts Unity C# — objets de scène, agents, aires, serveur REST (`NoesisObject`, `NoesisAgent`, `NoesisArea`, `NoesisMovable`, `NoesisInteractable`, `NoesisRegistry`, `NoesisVoice`, `NoesisServer`) |
| `Assets/Scripts/Noesis/RestAPI/` | Routes HTTP exposées par Unity (`/scene/*`, `/interact`, `/object/*`) |
| `Assets/Scenes/` | Scène Unity principale (`SampleScene`) |
| `Docker-Noesis/` | Backend conteneurisé (docker-compose) |
| `Docker-Noesis/Noesis-Whisper/` | Serveur WebSocket Speech-to-Text (Faster-Whisper) + client LLM |
| `Docker-Noesis/Noesis-MCP/` | Serveur MCP (FastMCP) exposant les tools consommés par le LLM |
| `Docker-Noesis/config/system_prompt.txt` | Prompt système du LLM (règles d'usage des tools, format de réponse) |
| `ARCHITECTURE.md` | Détail des services Docker, endpoints REST et tools MCP |

## Services (Docker)

Lancés via `Docker-Noesis/docker-compose.yml` :

| Service | Rôle | Port |
|---|---|---|
| `noesis-whisper` | Speech-to-text (FR) + orchestration LLM | 9090 (WebSocket) |
| `noesis-mcp` | Serveur MCP — pont LLM ↔ Unity | 8765 (SSE) |
| `noesis-ollama` | Inférence LLM locale (Mistral, Qwen3-VL pour la vision) | 11434 |
| `noesis-kokoro` | Text-to-speech FR (GPU) | 8880 |
| `noesis-webui` | Interface web de chat pour Ollama (debug/tests) | 3000 |

Unity, lui, tourne en dehors de Docker (Éditeur ou build) et expose son propre serveur REST sur le port `8080`, joint depuis les conteneurs via `host.docker.internal`.

## Démarrage

1. **Backend** : `cp Docker-Noesis/.env.example Docker-Noesis/.env` puis ajuster les valeurs (clé LLM distante si besoin), puis `cd Docker-Noesis && docker compose up --build`.
2. **Unity** : ouvrir le projet (`Assembly-CSharp.csproj` / `Noesis.slnx`) et lancer la scène `SampleScene` — le serveur REST `:8080` démarre avec la scène.
3. **Client vocal** : `NoesisVoice` (dans la scène Unity) se connecte au WebSocket Whisper (`:9090`) pour envoyer l'audio micro et recevoir la réponse (texte + audio TTS).

## Concepts clés côté Unity

- **`NoesisObject`** : base de tout objet de scène identifiable (id, nom affiché, type, zone).
- **`NoesisAgent`** : agent IA (NavMesh) piloté par une machine à états pour aller chercher/poser des objets.
- **`NoesisMovable`** / **`NoesisInteractable`** : rendent un objet déplaçable / interactif (avec ses actions possibles).
- **`NoesisArea`** : zone déclencheur assignant une `currentArea` aux objets qui y entrent.
- **`NoesisRegistry`** : suivi en temps réel des objets proches et de leur position relative (utile pour le placement directionnel).

## Types d'objets

`Seating` · `Table` · `Storage` · `Lighting` · `Decorative` · `Structure` · `Agent`

## En savoir plus

Pour le détail des endpoints REST Unity, des tools MCP disponibles et du diagramme de flux complet, voir [ARCHITECTURE.md](ARCHITECTURE.md).
