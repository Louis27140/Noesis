from mcp.server.fastmcp import FastMCP
import requests
import os

UNITY_BASE = "http://host.docker.internal:8080"
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://noesis-ollama:11434")
VL_MODEL = os.getenv("VL_MODEL", "qwen3-vl:latest")
mcp = FastMCP("Noesis MCP Server")

@mcp.tool()
def resolve_object(object_name: str) -> dict:
    """Resolve a scene object by name using fuzzy matching.
    object_name: the name of the object or agent as the user said it.
    Returns {name, id, isMovable, isInteractable, interactableComponents, currentArea} or null.
    Use resolve_by_type instead when the user refers to a category (e.g. "les lumières", "les chaises")."""
    r = requests.post(f"{UNITY_BASE}/scene/resolve", json={"names": [object_name]})
    results = r.json()
    return results[0] if results else None

@mcp.tool()
def resolve_by_type(object_type: str) -> list:
    """Resolve all scene objects belonging to a type. Use when the user refers to a category rather than a specific object.
    type_name must be one of: Seating, Table, Storage, Lighting, Decorative, Structure.
    Returns a list of {name, id, isMovable, isInteractable, interactableComponents, currentArea}."""
    r = requests.post(f"{UNITY_BASE}/scene/resolve-type", json={"names": [object_type]})
    return r.text


@mcp.tool()
def interact(actions: list[dict]) -> list:
    """Interact with one or more Neosis Objects in the Unity scene.
    actions is a list of {id, action} dicts where action matches one of the object's interactableComponents.
    Returns a list of dicts with {id, action} describing the resulting interactions."""
    r = requests.post(f"{UNITY_BASE}/interact", json={"actions": actions})
    return r.text

@mcp.tool()
def place_object_near(agent_id: str, object_id: str, anchor_id: str, direction: str, distance: float) -> dict:
    """Command an agent to place an object at a position on the floor relative to an anchor object.
    agent_id: ID of an idle agent (resolve via resolve_objects from the available agent names).
    object_id: ID of the movable object to place.
    anchor_id: ID of the reference object.
    direction: one of 'in front', 'front right', 'right', 'back right', 'behind', 'back left', 'left', 'front left'.
    distance: distance in meters from the anchor.
    The placed object will face the anchor automatically."""
    r = requests.post(f"{UNITY_BASE}/object/place-near", json={
        "agentId": agent_id,
        "objectId": object_id,
        "anchorId": anchor_id,
        "direction": direction,
        "distance": distance
    })
    return r.text

@mcp.tool()
def move_object(agent_id: str, object_id: str, target_id: str) -> dict:
    """Command an agent to pick up an object and place it on top of a surface.
    agent_id: ID of an idle agent (resolve via resolve_objects from the available agent names).
    object_id: ID of a movable object (isMovable must be true).
    target_id: ID of the destination surface object."""
    r = requests.post(f"{UNITY_BASE}/object/move", json={
        "agentId": agent_id,
        "objectId": object_id,
        "targetId": target_id
    })
    return r.text

if __name__ == "__main__":
    import uvicorn
    from starlette.applications import Starlette
    from starlette.routing import Route, Mount
    from mcp.server.sse import SseServerTransport

    sse = SseServerTransport("/messages/")

    async def handle_sse(request):
        async with sse.connect_sse(request.scope, request.receive, request._send) as streams:
            await mcp._mcp_server.run(*streams, mcp._mcp_server.create_initialization_options())

    app = Starlette(routes=[
        Route("/sse", endpoint=handle_sse),
        Mount("/messages", app=sse.handle_post_message),
    ])

    uvicorn.run(app, host="0.0.0.0", port=8765)
