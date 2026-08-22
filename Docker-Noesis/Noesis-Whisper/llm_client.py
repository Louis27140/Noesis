import os
import json
import copy
import time
import asyncio
import requests
from typing import Callable, Awaitable
from openai import AsyncOpenAI, APITimeoutError
from mcp import ClientSession
from mcp.client.sse import sse_client
import scene_cache

# Client async : indispensable pour que les étapes indépendantes (les
# resolve_object/resolve_objects/resolve_by_type d'un même bloc) tournent
# réellement en parallèle via asyncio.gather — un client sync bloquerait la
# boucle événementielle et annulerait tout gain de parallélisation.
client = AsyncOpenAI(
    api_key=os.getenv("LLM_API_KEY", "lmstudio"),
    base_url=os.getenv("LLM_BASE_URL", "http://noesis-llamacpp:8080/v1")
)
MODEL        = os.getenv("LLM_MODEL", "mistral")
MCP_URL      = os.getenv("MCP_URL", "http://noesis-mcp:8765")
KOKORO_URL   = os.getenv("KOKORO_URL", "http://noesis-kokoro:8880")
UNITY_BASE   = os.getenv("UNITY_BASE_URL", "http://host.docker.internal:8080")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_fr")
MAX_HISTORY  = int(os.getenv("MAX_HISTORY", "10"))
TEMPERATURE  = float(os.getenv("LLM_TEMPERATURE", "0.1"))
MAX_REPLAN   = int(os.getenv("MAX_REPLAN", "2"))

# Marge (secondes) ajoutée au budget attendu de chaque type d'appel/action
# avant de déclencher le fallback correspondant.
TIMEOUT_MARGIN = float(os.getenv("TIMEOUT_MARGIN", "3"))

# Budget (secondes) attendu pour chaque type de call LLM, avant marge.
PLANNER_TIMEOUT_BASELINE   = float(os.getenv("PLANNER_TIMEOUT_BASELINE", "8"))
EXECUTOR_TIMEOUT_BASELINE  = float(os.getenv("EXECUTOR_TIMEOUT_BASELINE", "3"))
SYNTHESIS_TIMEOUT_BASELINE = float(os.getenv("SYNTHESIS_TIMEOUT_BASELINE", "3"))

# Budget (secondes) attendu pour l'exécution réelle de chaque tool côté Unity,
# au-delà du call LLM qui en choisit les paramètres — une action physique
# (déplacer un objet) prend plus longtemps qu'une simple résolution.
TOOL_TIMEOUT_BASELINE = {
    "resolve_object": 2.0,
    "resolve_objects": 2.0,
    "resolve_by_type": 2.0,
    "interact": 3.0,
    "move_object": 10.0,
    "place_object_near": 10.0,
}
DEFAULT_TOOL_TIMEOUT_BASELINE = float(os.getenv("DEFAULT_TOOL_TIMEOUT_BASELINE", "5"))


def _timeout_for(baseline: float) -> float:
    return baseline + TIMEOUT_MARGIN


MCP_HEADERS = {"Host": "noesis-mcp"}

conversation_history = []

# Tool synthétique local (jamais enregistré côté FastMCP) que l'exécuteur peut
# appeler à la place du tool de l'étape quand l'intention ne peut pas être
# résolue sans ambiguïté avec les données de scène disponibles.
REPLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "replan_needed",
        "description": (
            "Call this instead of the step's tool when the step's intent cannot be "
            "resolved unambiguously with the currently available scene data "
            "(object not found, several equally-likely candidates, a prerequisite "
            "missing from an earlier step, etc.)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Why this step cannot be resolved."}
            },
            "required": ["reason"],
        },
    },
}


def load_system_prompt() -> str:
    path = "/app/config/system_prompt.txt"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return "You are Noesis, a helpful assistant."


def _split_prompt_sections(raw: str) -> dict[str, str]:
    """Découpe system_prompt.txt en sections marquées par des lignes '## NOM'.
    Le texte avant la première section (le préambule/persona) est gardé sous
    la clé "". Permet à chaque phase (planner/executor/synthesis) de ne
    recevoir que les règles qui la concernent, au lieu du prompt complet."""
    sections: dict[str, str] = {}
    current = ""
    buf: list[str] = []
    for line in raw.splitlines():
        if line.startswith("## "):
            sections[current] = "\n".join(buf).strip()
            current = line[3:].strip()
            buf = []
        else:
            buf.append(line)
    sections[current] = "\n".join(buf).strip()
    return sections


def _compose_prompt(sections: dict[str, str], *names: str) -> str:
    """Assemble le préambule + les sections demandées (dans l'ordre), en
    ignorant celles absentes/vides."""
    parts = [sections.get("", "")] + [sections[n] for n in names if sections.get(n)]
    return "\n\n".join(p for p in parts if p)


def get_idle_agent_names() -> str:
    # Lecture du cache RAM (scene_cache), alimenté par les events WS d'Unity
    # — plus d'aller-retour HTTP vers Unity ici (cf. whisper_server.handle).
    return ", ".join(scene_cache.idle_agent_names())


def get_scene_vocabulary_names() -> str:
    return ", ".join(scene_cache.vocabulary_names())


def trim_history():
    global conversation_history
    if len(conversation_history) > MAX_HISTORY:
        conversation_history = conversation_history[-MAX_HISTORY:]


def text_to_speech(text: str) -> bytes:
    r = requests.post(f"{KOKORO_URL}/v1/audio/speech", json={
        "model": "kokoro",
        "input": text,
        "voice": KOKORO_VOICE,
        "response_format": "wav"
    })
    return r.content


def set_thinking(value: bool):
    try:
        requests.post(f"{UNITY_BASE}/agent/thinking", json={"thinking": value}, timeout=1)
    except Exception:
        pass


def _tag_switch(messages: list, switch: str) -> list:
    """Copie `messages` en ajoutant le soft-switch Qwen3 (/think ou /no_think)
    au contenu du dernier message. Ne mute jamais la liste d'origine — les
    switches ne doivent jamais être persistés dans conversation_history ou
    exec_messages."""
    if not messages:
        return messages
    last = messages[-1]
    return messages[:-1] + [{**last, "content": f"{last['content']} {switch}"}]


def _build_planner_tool(tool_names: list) -> dict:
    return {
        "type": "function",
        "function": {
            "name": "submit_plan",
            "description": (
                "Submit the ordered list of steps needed to satisfy the user's request. "
                "The plan MUST cover the request end-to-end: if the user asked for an "
                "action (move, place, interact...), the LAST step must be that actual "
                "action — resolution steps (resolve_object/resolve_objects/resolve_by_type) alone are "
                "never a complete plan for an action request, they only gather the ids "
                "the final action needs. Leave steps empty and fill direct_reply only "
                "when no tool call is needed at all (chit-chat, or answerable from "
                "conversation history alone)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tool": {"type": "string", "enum": tool_names},
                                "intent": {
                                    "type": "string",
                                    "description": (
                                        "What this step must accomplish, in natural language, "
                                        "with enough detail (object names, direction, agent...) "
                                        "for a later step to resolve exact parameters."
                                    ),
                                },
                            },
                            "required": ["tool", "intent"],
                        },
                    },
                    "direct_reply": {
                        "type": ["string", "null"],
                        "description": "Direct spoken French reply, used only when steps is empty.",
                    },
                },
                "required": ["steps"],
            },
        },
    }


def _log_latency(label: str, elapsed: float, extra: str = ""):
    print(f"[Noesis][latency] {label} {elapsed:.2f}s{extra}")


# Tools qui ne modifient pas la scène : des étapes consécutives utilisant
# uniquement ces tools sont indépendantes entre elles (ex. résoudre l'objet,
# la cible et l'agent d'un déplacement) et peuvent tourner en parallèle.
# Toute étape qui modifie la scène (interact/move_object/place_object_near)
# reste seule dans son bloc, exécutée séquentiellement.
READ_ONLY_TOOLS = {"resolve_object", "resolve_objects", "resolve_by_type"}


def _partition_into_blocks(steps: list) -> list[list[int]]:
    """Regroupe les indices d'étapes consécutives en lecture seule dans un
    même bloc (parallélisable) ; toute autre étape forme son propre bloc."""
    blocks: list[list[int]] = []
    current: list[int] = []
    for idx, step in enumerate(steps):
        if step.get("tool") in READ_ONLY_TOOLS:
            current.append(idx)
            continue
        if current:
            blocks.append(current)
            current = []
        blocks.append([idx])
    if current:
        blocks.append(current)
    return blocks


# Grammaire contrainte (llama.cpp construit une grammaire GBNF à partir du
# JSON Schema des tool-calls) : ces paramètres référencent toujours un id déjà
# résolu par une étape précédente (jamais du texte libre), donc on peut les
# contraindre par enum. Le modèle devient incapable d'halluciner un id qui
# n'existe pas dans la scène. Jamais appliqué à resolve_object/resolve_objects
# (object_name/object_names sont du texte libre — contraindre casserait le
# fuzzy matching qui est toute la raison d'être de ces tools).
#
# Important : l'enum est restreint aux ids déjà VUS dans les résultats de
# resolve_* de ce tour (cf. _collect_resolved_ids), pas à tout scene_cache.
# Un essai à "tout scene_cache" a régressé en pratique (déplacer un objet sur
# "la table basse" a fini posé sur "la table" tout court) : avec des ids
# opaques (GUID) et aucun indice sémantique dans l'enum lui-même, présenter
# TOUS les objets de la scène comme choix valides donne au modèle plus de
# façons de piocher un id qui n'est pas halluciné mais reste le mauvais objet.
# Restreindre aux 2-3 ids déjà résolus pour cette étape élimine ce risque au
# lieu de le déplacer.
ID_ENUM_PREDICATES = {
    "move_object": {
        "agent_id": scene_cache.is_idle_agent,
        "object_id": scene_cache.is_movable,
        "target_id": scene_cache.exists,
    },
    "place_object_near": {
        "agent_id": scene_cache.is_idle_agent,
        "object_id": scene_cache.is_movable,
        "anchor_id": scene_cache.exists,
    },
}

# Enums statiques (jamais dépendants de la scène) pour les paramètres dont
# l'ensemble de valeurs valides est fixe — coût nul, même bénéfice.
STATIC_ENUMS = {
    "place_object_near": {
        "direction": ["in front", "front right", "right", "back right", "behind", "back left", "left", "front left"],
    },
    "resolve_by_type": {
        "object_type": ["Seating", "Table", "Storage", "Lighting", "Decorative", "Structure"],
    },
}


def _collect_resolved_ids(messages: list) -> set[str]:
    """Ids déjà vus dans les résultats resolve_object/resolve_objects/
    resolve_by_type de ce tour (messages `role: tool` de exec_messages) —
    c'est l'ensemble sur lequel on restreint les enums ci-dessus, jamais tout
    scene_cache (cf. commentaire de ID_ENUM_PREDICATES)."""
    ids: set[str] = set()

    def _walk(node):
        if isinstance(node, dict):
            oid = node.get("id")
            if isinstance(oid, str):
                ids.add(oid)
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    for msg in messages:
        # exec_messages mélange des dicts qu'on construit nous-mêmes (role
        # user/tool) ET l'objet message brut du SDK OpenAI (role assistant,
        # cf. réponse.choices[0].message dans _call_executor_step) — ce
        # dernier n'a pas de .get(), d'où cet accès tolérant aux deux formes.
        role = msg.get("role") if isinstance(msg, dict) else getattr(msg, "role", None)
        if role != "tool":
            continue
        content = msg.get("content") if isinstance(msg, dict) else getattr(msg, "content", None)
        if not isinstance(content, str):
            continue
        try:
            _walk(json.loads(content))
        except Exception:
            continue
    return ids


def _constrained_tool_spec(tool_name: str, spec: dict, resolved_ids: set[str]) -> dict:
    """Copie `spec` (le tool_spec FastMCP tel quel) en ajoutant un `enum` aux
    propriétés listées ci-dessus. Ne mute jamais `spec` : plusieurs étapes
    d'un même bloc peuvent utiliser le même tool_spec de base en parallèle."""
    props = spec.get("function", {}).get("parameters", {}).get("properties")
    if not props:
        return spec

    patched = copy.deepcopy(spec)
    patched_props = patched["function"]["parameters"]["properties"]

    for prop, values in STATIC_ENUMS.get(tool_name, {}).items():
        if prop in patched_props:
            patched_props[prop]["enum"] = values

    for prop, predicate in ID_ENUM_PREDICATES.get(tool_name, {}).items():
        if prop not in patched_props:
            continue
        values = [oid for oid in resolved_ids if predicate(oid)]
        # Rien de résolu pour ce rôle : ne pas poser un enum à liste vide, ça
        # rendrait le paramètre non satisfiable et bloquerait la génération
        # plutôt que de laisser l'appel échouer normalement côté Unity avec
        # un message d'erreur exploitable.
        if values:
            patched_props[prop]["enum"] = values

    return patched


# Rappel empiriquement nécessaire pour ce modèle/quant : les descriptions de
# tools seules (et même un message system dédié) ne suffisent pas à empêcher
# des plans tronqués qui s'arrêtent aux resolve_object sans jamais inclure
# l'action elle-même. Ce n'est efficace que collé au tour user — testé.
PLAN_COMPLETENESS_REMINDER = (
    "Rappel: si la demande implique une action (déplacer, placer, interagir...), "
    "le plan doit se terminer par cette action elle-même (move_object / interact / "
    "place_object_near), pas seulement par les résolutions qui la précèdent. Un "
    "plan qui ne contient que des resolve_object/resolve_objects/resolve_by_type pour une demande "
    "d'action est incomplet et invalide."
)


async def _call_planner(base_messages: list, planner_tool: dict) -> tuple[dict, float]:
    last = base_messages[-1]
    reminded = base_messages[:-1] + [{
        **last, "content": f"{last['content']}\n\n{PLAN_COMPLETENESS_REMINDER}",
    }]
    messages = _tag_switch(reminded, "/think")
    t0 = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=[planner_tool],
            tool_choice={"type": "function", "function": {"name": "submit_plan"}},
            temperature=TEMPERATURE,
            extra_body={
                "thinking": {"type": "enabled"},
                "chat_template_kwargs": {"enable_thinking": True},
            },
            timeout=_timeout_for(PLANNER_TIMEOUT_BASELINE),
        )
    except APITimeoutError:
        elapsed = time.perf_counter() - t0
        _log_latency("planning", elapsed, " -> TIMEOUT (fallback)")
        return {
            "steps": [],
            "direct_reply": "Désolé, je n'ai pas pu répondre assez vite, tu peux répéter ?",
        }, elapsed
    except Exception as e:
        # Ne jamais laisser une erreur API (ex. le serveur LLM rejette le
        # schéma/la grammaire d'un tool) remonter non catchée : sans ce filet,
        # ça tue silencieusement tout le handler WS appelant (aucune réponse,
        # aucun audio, rien) — cf. handle() dans whisper_server.py.
        elapsed = time.perf_counter() - t0
        _log_latency("planning", elapsed, f" -> ERREUR (fallback): {e}")
        return {
            "steps": [],
            "direct_reply": "Désolé, une erreur est survenue, tu peux répéter ?",
        }, elapsed
    elapsed = time.perf_counter() - t0
    msg = response.choices[0].message

    if not msg.tool_calls:
        _log_latency("planning", elapsed, " (no plan produced)")
        return {"steps": [], "direct_reply": None}, elapsed

    try:
        plan = json.loads(msg.tool_calls[0].function.arguments)
    except Exception as e:
        print(f"[Noesis] Failed to parse plan: {e}")
        plan = {"steps": [], "direct_reply": None}

    plan.setdefault("steps", [])
    plan.setdefault("direct_reply", None)
    _log_latency("planning", elapsed, f" steps={len(plan['steps'])}")
    return plan, elapsed


async def _call_executor_step(
    exec_messages: list, step: dict, index: int, total: int,
    tool_spec: dict, agent_names: str, scene_vocab: str, session: ClientSession,
) -> tuple[str, float, str, list]:
    """Traduit l'intention d'une étape en appel d'outil concret. Ne mute
    jamais exec_messages (lecture seule) : plusieurs étapes indépendantes
    d'un même bloc peuvent ainsi tourner en parallèle sans se marcher dessus,
    chacune voyant le même contexte de départ. Retourne (status, elapsed,
    note, messages_to_append) avec status in {"ok", "error", "replan"} —
    c'est à l'appelant d'ajouter messages_to_append à exec_messages, dans
    l'ordre des étapes, une fois le bloc entier terminé."""
    step_prompt = {
        "role": "user",
        "content": (
            f"Étape {index}/{total} — outil prévu: {step['tool']}\n"
            f"Intention: {step['intent']}\n"
            f"Agents libres: {agent_names or 'aucun'}\n"
            f"Objets de la scène: {scene_vocab or 'aucun'}\n"
            f"Traduis cette intention en un appel concret de {step['tool']} avec des "
            f"paramètres précis. Si l'intention concerne plusieurs éléments (par exemple "
            f"tous les objets d'un type renvoyés par une étape précédente), inclus-les "
            f"TOUS dans l'appel (une entrée par élément), pas seulement le premier. "
            f"Si l'intention ne peut pas être résolue sans ambiguïté avec ces données "
            f"(objet introuvable, candidats multiples, information manquante d'une étape "
            f"précédente), appelle replan_needed avec la raison."
        ),
    }
    call_messages = _tag_switch(exec_messages + [step_prompt], "/no_think")
    label = f"step {index}/{total} {step['tool']}"
    resolved_ids = _collect_resolved_ids(exec_messages)
    constrained_spec = _constrained_tool_spec(step["tool"], tool_spec, resolved_ids)

    t0 = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=MODEL,
            messages=call_messages,
            tools=[constrained_spec, REPLAN_TOOL],
            tool_choice="required",
            temperature=TEMPERATURE,
            extra_body={
                "thinking": {"type": "disabled"},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=_timeout_for(EXECUTOR_TIMEOUT_BASELINE),
        )
    except APITimeoutError:
        elapsed = time.perf_counter() - t0
        _log_latency(label, elapsed, " -> TIMEOUT decision (replan)")
        return "replan", elapsed, "délai dépassé pour décider des paramètres de l'action", []
    except Exception as e:
        # Cf. commentaire équivalent dans _call_planner : sans ce filet, une
        # erreur API (ex. le serveur LLM rejette le schéma contraint par enum
        # de _constrained_tool_spec) tue tout le tour en silence côté client.
        # On loggue le schéma envoyé : c'est le point d'entrée le plus probable
        # d'un rejet lié à la contrainte de grammaire (cf. ID_ENUM_PREDICATES).
        elapsed = time.perf_counter() - t0
        _log_latency(label, elapsed, f" -> ERREUR API (replan): {e}")
        print(f"[Noesis] tool_spec envoyé pour '{step['tool']}': {json.dumps(constrained_spec)}")
        return "replan", elapsed, f"erreur lors de la décision des paramètres de l'action: {e}", []

    elapsed = time.perf_counter() - t0
    msg = response.choices[0].message

    if not msg.tool_calls:
        _log_latency(label, elapsed, " -> no tool_call (replan)")
        return "replan", elapsed, "l'exécuteur n'a pas produit d'appel d'outil", []

    tool_call = msg.tool_calls[0]

    if tool_call.function.name == "replan_needed":
        try:
            reason = json.loads(tool_call.function.arguments).get("reason", "raison inconnue")
        except Exception:
            reason = "raison inconnue"
        _log_latency(label, elapsed, f" -> replan_needed ({reason})")
        return "replan", elapsed, reason, [step_prompt, msg]

    tool_timeout = TOOL_TIMEOUT_BASELINE.get(step["tool"], DEFAULT_TOOL_TIMEOUT_BASELINE) + TIMEOUT_MARGIN
    t_tool0 = time.perf_counter()
    try:
        args = json.loads(tool_call.function.arguments)
        result = await asyncio.wait_for(session.call_tool(step["tool"], args), timeout=tool_timeout)
        content = result.content[0].text if result.content else "no result"
        status = "ok"
    except asyncio.TimeoutError:
        content = f"error: délai dépassé ({tool_timeout:.0f}s) pour l'action {step['tool']}"
        status = "error"
    except Exception as e:
        content = f"error: {e}"
        status = "error"
    t_tool = time.perf_counter() - t_tool0

    tool_result_msg = {"role": "tool", "tool_call_id": tool_call.id, "content": content}
    total_elapsed = elapsed + t_tool
    _log_latency(
        label, total_elapsed,
        f" -> {status} (decision={elapsed:.2f}s, action={t_tool:.2f}s / budget={tool_timeout:.0f}s)",
    )
    return status, total_elapsed, content, [step_prompt, msg, tool_result_msg]


async def _call_synthesis(system_prompt: str, trace: list[str]) -> tuple[str, float]:
    """Compose la réponse orale finale à partir d'un journal texte des actions
    déjà effectuées — jamais à partir des messages bruts assistant/tool_calls,
    dont le format JSON/outil a tendance à "contaminer" la réponse du modèle."""
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Actions exécutées pour répondre à la demande:\n"
                + "\n".join(trace or ["aucune action nécessaire"])
                + "\n\nRéponds maintenant à l'utilisateur, en français, en une ou deux "
                "phrases orales courtes, en suivant le format défini plus haut. Ne produis "
                "ni JSON, ni liste, ni identifiants techniques : dis seulement, en langage "
                "parlé et de façon concise, ce qui a été fait."
            ),
        },
    ]
    call_messages = _tag_switch(messages, "/no_think")
    t0 = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=MODEL,
            messages=call_messages,
            temperature=TEMPERATURE,
            extra_body={
                "thinking": {"type": "disabled"},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=_timeout_for(SYNTHESIS_TIMEOUT_BASELINE),
        )
    except APITimeoutError:
        elapsed = time.perf_counter() - t0
        _log_latency("synthesis", elapsed, " -> TIMEOUT (fallback)")
        return ("C'est fait." if trace else "D'accord."), elapsed
    except Exception as e:
        # Cf. commentaire équivalent dans _call_planner.
        elapsed = time.perf_counter() - t0
        _log_latency("synthesis", elapsed, f" -> ERREUR (fallback): {e}")
        return ("C'est fait." if trace else "D'accord."), elapsed
    elapsed = time.perf_counter() - t0
    reply = response.choices[0].message.content or "D'accord."
    _log_latency("synthesis", elapsed)
    return reply, elapsed


# Phrases fixes plutôt que l'intention brute du plan : l'intention n'est pas
# fiablement en français selon les runs (le modèle la rédige parfois en
# anglais), et un ack mi-français mi-anglais serait pire qu'un ack générique.
# Jamais une confirmation de succès (cf. EXECUTION_RULES : ne jamais
# confirmer sans avoir reçu {"status":"ok"}).
ACK_TEXT_BY_TOOL = {
    "move_object": "D'accord, je déplace l'objet.",
    "place_object_near": "D'accord, je place l'objet.",
    "interact": "D'accord, j'interagis avec l'objet.",
}


def _build_ack_text(tool: str) -> str:
    return ACK_TEXT_BY_TOOL.get(tool, "D'accord, je m'en occupe.")


async def ask_llm(transcript: str, on_ack: "Callable[[str, bytes], Awaitable[None]] | None" = None) -> tuple[str, bytes]:
    set_thinking(True)
    try:
        return await _ask_llm_inner(transcript, on_ack)
    finally:
        set_thinking(False)


async def _ask_llm_inner(
    transcript: str, on_ack: "Callable[[str, bytes], Awaitable[None]] | None" = None
) -> tuple[str, bytes]:
    conversation_history.append({"role": "user", "content": transcript})
    trim_history()

    agent_names = get_idle_agent_names()
    scene_vocab = get_scene_vocabulary_names()
    sections = _split_prompt_sections(load_system_prompt())
    sections["SCENE_CONTEXT"] = (
        sections.get("SCENE_CONTEXT", "")
        .replace("{AGENT_NAMES}", agent_names)
        .replace("{OBJECT_NAMES}", scene_vocab)
    )
    # Chaque phase ne reçoit que les sections qui la concernent : le
    # planificateur a besoin du contexte complet (règles de planification,
    # scène, flows) pour produire un bon plan ; l'exécuteur n'a besoin que
    # des flows (défauts de paramètres) — la scène lui est réinjectée à jour
    # à chaque étape via le step_prompt, pas via ce system prompt ; la
    # synthèse n'a besoin que des règles d'interprétation des résultats et du
    # format de sortie vocal, jamais des tools/flows/scène.
    planner_prompt = _compose_prompt(sections, "PLANNING_RULES", "SCENE_CONTEXT", "FLOWS")
    executor_prompt = _compose_prompt(sections, "FLOWS")
    synthesis_prompt = _compose_prompt(sections, "EXECUTION_RULES", "OUTPUT_FORMAT")

    turn_t0 = time.perf_counter()
    global_trace: list[str] = []  # journal texte de toutes les actions réussies du tour
    last_failure: str | None = None
    planning_time_total = 0.0
    execution_time_total = 0.0
    synthesis_time = 0.0
    replan_rounds = 0
    ack_sent = False
    reply = None

    async with sse_client(f"{MCP_URL}/sse", headers=MCP_HEADERS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            raw_tools = await session.list_tools()
            tool_specs = {
                t.name: {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.inputSchema,
                    },
                }
                for t in raw_tools.tools
            }
            print(f"[Noesis] Tools: {list(tool_specs.keys())}")

            planner_tool = _build_planner_tool(list(tool_specs.keys()))
            tools_summary = "\n".join(
                f"- {name}: {spec['function']['description']}"
                for name, spec in tool_specs.items()
            )

            for _round in range(MAX_REPLAN + 1):
                planner_messages = [
                    {"role": "system", "content": planner_prompt},
                    {"role": "system", "content": f"Outils disponibles pour la planification:\n{tools_summary}"},
                ] + list(conversation_history)
                if global_trace or last_failure:
                    note = ""
                    if global_trace:
                        note += (
                            "Actions déjà exécutées avec succès dans ce tour "
                            "(ne pas les répéter):\n" + "\n".join(global_trace) + "\n"
                        )
                    if last_failure:
                        note += f"Échec à corriger: {last_failure}"
                    planner_messages.append({
                        "role": "user",
                        "content": f"[Replanification requise]\n{note}",
                    })

                plan, t_plan = await _call_planner(planner_messages, planner_tool)
                planning_time_total += t_plan

                steps = plan.get("steps") or []
                if not steps:
                    reply = plan.get("direct_reply") or "D'accord."
                    break

                unknown = next((s for s in steps if s.get("tool") not in tool_specs), None)
                if unknown is not None:
                    last_failure = f"Étape '{unknown.get('intent', '?')}': outil '{unknown.get('tool')}' inconnu."
                    replan_rounds += 1
                    continue

                if on_ack is not None and not ack_sent:
                    mutating_step = next((s for s in steps if s.get("tool") not in READ_ONLY_TOOLS), None)
                    if mutating_step is not None:
                        ack_sent = True
                        ack_text = _build_ack_text(mutating_step["tool"])
                        print(f"[Noesis] Ack: {ack_text}")
                        await on_ack(ack_text, text_to_speech(ack_text))

                exec_messages = [{"role": "system", "content": executor_prompt}]
                round_failed = False

                for block in _partition_into_blocks(steps):
                    agent_names = get_idle_agent_names()
                    scene_vocab = get_scene_vocabulary_names()

                    block_t0 = time.perf_counter()
                    results = await asyncio.gather(*(
                        _call_executor_step(
                            exec_messages, steps[idx], idx + 1, len(steps),
                            tool_specs[steps[idx]["tool"]], agent_names, scene_vocab, session,
                        )
                        for idx in block
                    ))
                    block_elapsed = time.perf_counter() - block_t0
                    execution_time_total += block_elapsed
                    if len(block) > 1:
                        _log_latency(
                            f"block steps {block[0] + 1}-{block[-1] + 1}/{len(steps)}",
                            block_elapsed,
                            f" ({len(block)} étapes en parallèle)",
                        )

                    block_failed = False
                    for idx, (status, t_step, note, msgs) in zip(block, results):
                        step = steps[idx]
                        exec_messages.extend(msgs)
                        if status == "replan":
                            last_failure = f"Étape '{step['intent']}' ({step['tool']}): {note}"
                            block_failed = True
                            continue
                        global_trace.append(f"{step['tool']} — {step['intent']} -> {note}")

                    if block_failed:
                        round_failed = True
                        break

                if round_failed:
                    replan_rounds += 1
                    continue

                reply, t_syn = await _call_synthesis(synthesis_prompt, global_trace)
                synthesis_time += t_syn
                break
            else:
                if global_trace:
                    fallback_trace = list(global_trace)
                    if last_failure:
                        fallback_trace.append(f"Non résolu: {last_failure}")
                    reply, t_syn = await _call_synthesis(synthesis_prompt, fallback_trace)
                    synthesis_time += t_syn
                else:
                    reply = "Je n'ai pas réussi à réaliser cette action."

    total_elapsed = time.perf_counter() - turn_t0
    print(
        f"[Noesis][latency] TOTAL turn={total_elapsed:.2f}s "
        f"planning={planning_time_total:.2f}s execution={execution_time_total:.2f}s "
        f"synthesis={synthesis_time:.2f}s replans={replan_rounds}"
    )

    conversation_history.append({"role": "assistant", "content": reply})
    print(f"[Noesis] Reply: {reply}")
    return reply, text_to_speech(reply)
