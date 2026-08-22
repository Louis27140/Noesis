# Architecture Python — Docker-Noesis

Périmètre : `Docker-Noesis/**` (le backend conteneurisé — pipeline vocal, LLM, MCP). Pour la scène Unity (C#), voir [../ARCHITECTURE.md](../ARCHITECTURE.md).

Quatre vues : services, cache de scène, pipeline de bout en bout, boucle planner/executor/synthèse.

## 1. Vue services

```mermaid
flowchart TB
    Unity[/"Unity :8080 REST\n(hors Docker, host.docker.internal)"/]
    Mic[/"Micro utilisateur\n(NoesisVoice, Unity)"/]

    subgraph Docker["Docker-Noesis"]
        WH["noesis-whisper\n:9090 WS (audio + events)\n:9091 HTTP (cache scène)"]
        MCP["noesis-mcp\n:8765 SSE"]
        LC["noesis-llamacpp\n:8080 OpenAI-compatible"]
        KO["noesis-kokoro\n:8880 TTS"]
    end

    Mic <-->|"WS :9090"| WH
    WH -->|"OpenAI API\n(planner/executor/synthesis)"| LC
    WH -->|"SSE :8765 (mcp SDK)\ntool calls"| MCP
    MCP -->|"HTTP :9091\nresolve / resolve-type / vocabulary / agents idle"| WH
    MCP -->|"REST :8080\ninteract / object/move / object/place-near"| Unity
    WH -->|"HTTP :8880\ntext_to_speech"| KO
```

`noesis-whisper` est le seul service qui parle à Unity en WebSocket (audio entrant + événements de scène) et le seul qui héberge le cache RAM de la scène. `noesis-mcp` ne touche jamais Unity pour une simple lecture : il lit le cache exposé par `noesis-whisper` sur `:9091` et ne fait un aller-retour REST vers Unity que pour les trois tools qui modifient réellement la scène (`interact`, `move_object`, `place_object_near`). `noesis-llamacpp` remplace l'ancien `noesis-ollama` — un seul serveur `llama.cpp` sert à la fois le LLM texte (planner/executor/synthesis) et le modèle de vision (`VL_MODEL`, déclaré mais pas encore câblé à un tool). `noesis-webui` (chat de debug pour Ollama) a été retiré avec `noesis-ollama`.

## 2. Cache de scène — `scene_cache.py`

```mermaid
sequenceDiagram
    participant U as Unity (NoesisVoice)
    participant W as noesis-whisper (WS :9090)
    participant C as scene_cache (RAM)
    participant M as noesis-mcp

    U->>W: connexion WS
    W-->>U: {"type":"request_snapshot"}
    U->>W: {"type":"snapshot", "objects":[...]}
    W->>C: apply_event(snapshot) — remplace tout

    Note over U,W: à chaque changement pertinent (spawn/OnDisable,<br/>NoesisArea, NoesisAgent.SetState, post-interact)
    U->>W: {"type":"update"/"spawn"/"destroy", ...}
    W->>C: apply_event(...) — upsert / retrait par id

    M->>W: POST :9091/resolve {names}
    W->>C: resolve(names) — fuzzy match (rapidfuzz, cutoff 60)
    C-->>M: [ResolvedObjectDto ou null, ...]
```

Le cache (`_objects: dict[id, dict]`) vit en mémoire dans le process `noesis-whisper`, sur l'unique event loop asyncio du serveur — aucune mutation ne contient d'`await`, donc pas besoin de verrou. Il remplace les appels HTTP synchrones que `noesis-mcp` (et avant lui `whisper_server`, pour le vocabulaire STT) faisaient vers Unity : `resolve`, `resolve_by_type`, `vocabulary_names`, `idle_agent_names` lisent maintenant toujours ce cache, jamais Unity directement. Une reconnexion WS déclenche systématiquement un nouveau `request_snapshot` pour rattraper les événements perdus pendant la coupure. Le cache expose aussi des accesseurs d'ids bruts (`idle_agent_ids`, `movable_object_ids`, `is_idle_agent`, `is_movable`, `exists`), utilisés uniquement par `llm_client` pour contraindre par énumération les paramètres `*_id` des tools mutants (§4) — jamais pour `resolve_object`/`resolve_objects`, dont l'entrée doit rester du texte libre pour le fuzzy matching.

## 3. Pipeline de bout en bout — `whisper_server.handle`

```mermaid
flowchart TD
    A["Audio bufferisé jusqu'à END"] --> B["Whisper STT (faster-whisper, fr)\ninitial_prompt = scene_cache.vocabulary_names()\nvad_filter, condition_on_previous_text=False"]
    B --> C["ask_llm(transcript, on_ack=send_turn)"]
    C -->|"ack (optionnel, dès qu'un plan mutant est prêt)"| D1["send_turn: texte + wav + END_AUDIO"]
    C -->|"réponse finale"| D2["send_turn: texte + wav + END_AUDIO"]
    D1 -.->|"même canal WS, deux tours possibles par requête"| D2
```

`handle()` échange en boucle sur la même connexion WS : les messages texte sont des événements de scène JSON (§2, jamais de trafic audio en texte) ; les messages binaires s'accumulent dans `audio_buffer` jusqu'au marqueur `END`. Le vocabulaire injecté dans `initial_prompt` de Whisper vient désormais du cache RAM et non plus d'un GET synchrone vers Unity. `ask_llm` peut envoyer **deux tours** de texte/audio pour une seule requête : un accusé de réception dès que le plan contient une action mutante (avant que l'action Unity, potentiellement longue, soit terminée), puis la réponse de synthèse finale. Un `try/except` de dernier recours entoure l'appel à `ask_llm` : toute exception imprévue renvoie quand même une réponse audio d'erreur plutôt que de tuer le handler en silence.

## 4. Boucle planner → executor → synthèse — `llm_client.ask_llm`

```mermaid
flowchart TD
    S["ask_llm(transcript)"] --> P["Planificateur\nsubmit_plan (tool_choice forcé), /think"]
    P -->|"steps vide"| DR["direct_reply"]
    P -->|"steps"| PB["Partition en blocs\n(resolve_object/resolve_objects/resolve_by_type\nconsécutifs = 1 bloc parallèle ; toute étape\nmutante = son propre bloc séquentiel)"]

    PB --> ACK{"1er bloc contenant\nune étape mutante ?"}
    ACK -->|"oui, une seule fois"| ACKSEND["on_ack: TTS immédiat\n(phrase fixe par tool)"]

    PB --> EX["Exécuteur par étape (asyncio.gather par bloc)\ntool_choice=required + replan_needed, /no_think\nenum contraint aux ids déjà résolus ce tour"]
    EX -->|"ok"| TR["Ajouté au trace texte du tour"]
    EX -->|"replan_needed / pas de tool_call / timeout / erreur API"| RP["Échec du bloc"]

    TR --> DONE{"Tous les blocs ok ?"}
    DONE -->|"oui"| SYN["Synthèse\n(à partir du trace texte, jamais des messages bruts)"]
    RP --> RC{"replan_rounds < MAX_REPLAN ?"}
    RC -->|"oui"| P
    RC -->|"non"| FB["Synthèse fallback\nsur le trace partiel + dernier échec"]

    SYN --> OUT["reply + text_to_speech(reply)"]
    FB --> OUT
    DR --> OUT
```

Points clés de cette réécriture (avant : un seul appel LLM avec tool-calling libre et boucle jusqu'à réponse finale) :

- **Planificateur** : produit une liste ordonnée d'étapes `{tool, intent}` en langage naturel plutôt que des appels d'outils concrets — un `submit_plan` à `tool_choice` forcé, avec un rappel collé au tour utilisateur (`PLAN_COMPLETENESS_REMINDER`) car les descriptions de tools seules ne suffisent pas, empiriquement, à empêcher des plans tronqués qui s'arrêtent aux `resolve_*` sans l'action finale.
- **Parallélisation par blocs** : les étapes `resolve_object`/`resolve_objects`/`resolve_by_type` consécutives (indépendantes, ne modifient rien) tournent en `asyncio.gather` dans un même bloc ; toute étape mutante (`interact`, `move_object`, `place_object_near`) reste seule dans son bloc, exécutée séquentiellement. Le client OpenAI est async pour que ce parallélisme soit réel.
- **Exécuteur par étape** : traduit une intention en appel d'outil concret, avec un tool de repli `replan_needed` que le modèle peut appeler à la place du tool prévu quand l'intention reste ambiguë avec les données de scène disponibles (objet introuvable, candidats multiples...).
- **Grammaire contrainte** : pour `move_object`/`place_object_near`, les paramètres `*_id` reçoivent un `enum` JSON Schema restreint aux ids **déjà vus dans les résultats `resolve_*` de ce tour** (jamais tout `scene_cache` — testé, et moins précis : avec des ids opaques et aucun indice sémantique dans l'énum, présenter tous les objets de la scène donne au modèle plus de façons de piocher un id valide mais qui reste le mauvais objet). `direction`/`object_type` reçoivent des énums statiques. Le modèle devient incapable d'halluciner un id inexistant.
- **Accusé de réception** : dès qu'un plan contient une étape mutante, une phrase fixe par tool (`ACK_TEXT_BY_TOOL`, jamais une confirmation de succès) part immédiatement en TTS via `on_ack`, sans attendre la fin de l'action Unity (jusqu'à 30 s pour un déplacement).
- **Replanification bornée** : `MAX_REPLAN` tours (défaut 2) ; chaque échec de bloc renvoie au planificateur avec les actions déjà réussies (à ne pas répéter) et la raison de l'échec. Épuisement → synthèse de repli sur le trace partiel, ou réponse d'échec générique s'il n'y a aucun trace.
- **Sections de prompt ciblées** : `system_prompt.txt` est découpé en sections `## NOM` (`PLANNING_RULES`, `SCENE_CONTEXT`, `FLOWS`, `EXECUTION_RULES`, `OUTPUT_FORMAT`) ; chaque phase ne reçoit que celles qui la concernent (le planificateur a besoin de la scène complète, l'exécuteur reçoit la scène à jour par étape via le prompt de step, la synthèse n'a besoin que du format de sortie vocal).
- **Synthèse** : compose la réponse orale finale à partir du **trace texte** des actions exécutées, jamais des messages bruts assistant/tool_calls — dont le JSON a tendance à contaminer la réponse.
- **Budgets et fallback** : un timeout dédié par phase (planner/executor/synthesis) et par tool (`TOOL_TIMEOUT_BASELINE`), chacun avec une marge (`TIMEOUT_MARGIN`) et un filet `except Exception` — une erreur API (schéma de grammaire rejeté, etc.) ne doit jamais remonter non catchée et tuer le tour en silence.

## 5. Tools MCP (`noesis-mcp/server.py`)

| Tool | Lit / écrit | Description |
|------|-------------|--------------|
| `resolve_object(object_name)` | cache (`:9091`) | Résout un objet par nom (fuzzy match), un seul. |
| `resolve_objects(object_names)` | cache (`:9091`) | Résout plusieurs objets en un seul aller-retour — à préférer dès qu'une étape a besoin de plus d'un id (objet + cible + agent...). |
| `resolve_by_type(object_type)` | cache (`:9091`) | Liste les objets d'un type. |
| `interact(actions)` | Unity (`:8080`) | Déclenche une ou plusieurs interactions. |
| `move_object(agent_id, object_id, target_id)` | Unity (`:8080`) | Pose un objet sur une surface. |
| `place_object_near(agent_id, object_id, anchor_id, direction, distance)` | Unity (`:8080`) | Pose au sol près d'une ancre (8 directions). |

## 6. Variables d'environnement clés

| Variable | Rôle |
|---|---|
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | Endpoint OpenAI-compatible du LLM texte — pointe par défaut sur `noesis-llamacpp:8080/v1`. |
| `VL_BASE_URL` / `VL_MODEL` | Même chose pour le modèle de vision (même serveur `noesis-llamacpp`) — déclaré, pas encore câblé à un tool. |
| `LLAMACPP_MODELS_DIR` | Dossier hôte des `.gguf`, monté dans `noesis-llamacpp:/models`. |
| `SCENE_CACHE_URL` | Base URL du cache de scène exposé par `noesis-whisper` (défaut `http://noesis-whisper:9091`), consommée par `noesis-mcp`. |
| `MCP_URL` | Base URL du serveur MCP, consommée par `noesis-whisper`. |
| `MAX_REPLAN` | Nombre de tours de replanification avant la synthèse de repli. |
| `PLANNER_TIMEOUT_BASELINE` / `EXECUTOR_TIMEOUT_BASELINE` / `SYNTHESIS_TIMEOUT_BASELINE` / `TIMEOUT_MARGIN` | Budgets timeout par phase LLM. |
| `KOKORO_URL` / `KOKORO_VOICE` | Endpoint TTS et voix française utilisés. |
| `MAX_HISTORY` | Taille de l'historique de conversation conservé. |
