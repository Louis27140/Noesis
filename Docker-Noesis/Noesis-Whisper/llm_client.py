import os
import json
import requests
from openai import OpenAI
from mcp import ClientSession
from mcp.client.sse import sse_client

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY", "ollama"),
    base_url=os.getenv("LLM_BASE_URL", "http://noesis-ollama:11434/v1")
)
MODEL        = os.getenv("LLM_MODEL", "mistral")
MCP_URL      = os.getenv("MCP_URL", "http://noesis-mcp:8765")
KOKORO_URL   = os.getenv("KOKORO_URL", "http://noesis-kokoro:8880")
UNITY_BASE   = os.getenv("UNITY_BASE", "http://host.docker.internal:8080")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_fr")
MAX_HISTORY  = int(os.getenv("MAX_HISTORY", "10"))
TEMPERATURE  = float(os.getenv("LLM_TEMPERATURE", "0.1"))
MAX_TOOL_DEPTH = 10

MCP_HEADERS = {"Host": "noesis-mcp"}

conversation_history = []

def load_system_prompt() -> str:
    path = "/app/config/system_prompt.txt"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return "You are Noesis, a helpful assistant."

def get_idle_agent_names() -> str:
    try:
        r = requests.get(f"{UNITY_BASE}/scene/agents/idle", timeout=2)
        names = r.json()
        if not names:
            return ""
        return ", ".join(names)
    except Exception:
        return ""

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

async def ask_llm(transcript: str) -> tuple[str, bytes]:
    set_thinking(True)
    try:
        return await _ask_llm_inner(transcript)
    finally:
        set_thinking(False)

async def _ask_llm_inner(transcript: str) -> tuple[str, bytes]:
    conversation_history.append({"role": "user", "content": transcript})
    trim_history()

    agent_names = get_idle_agent_names()
    system_prompt = load_system_prompt().replace("{AGENT_NAMES}", agent_names)
    messages = [{"role": "system", "content": system_prompt}] + list(conversation_history)

    async with sse_client(f"{MCP_URL}/sse", headers=MCP_HEADERS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            raw_tools = await session.list_tools()
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.inputSchema,
                    }
                }
                for t in raw_tools.tools
            ]
            print(f"[Noesis] Tools: {[t['function']['name'] for t in tools]}")

            for depth in range(MAX_TOOL_DEPTH):
                response = client.chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                    temperature=TEMPERATURE,
                    extra_body={"thinking": {"type": "disabled"}},
                )

                msg = response.choices[0].message
                print(f"[Noesis] Tool calls: {msg.tool_calls}")

                if not msg.tool_calls:
                    reply = msg.content or ""
                    conversation_history.append({"role": "assistant", "content": reply})
                    print(f"[Noesis] Reply: {reply}")
                    return reply, text_to_speech(reply)

                messages.append(msg)
                for tool_call in msg.tool_calls:
                    try:
                        args = json.loads(tool_call.function.arguments)
                        result = await session.call_tool(tool_call.function.name, args)
                        content = result.content[0].text if result.content else "no result"
                    except Exception as e:
                        content = f"error: {e}"
                    print(f"[Noesis] Tool {tool_call.function.name} → {content}")
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": content,
                    })

    reply = "Je n'ai pas pu obtenir une réponse."
    conversation_history.append({"role": "assistant", "content": reply})
    return reply, text_to_speech(reply)
