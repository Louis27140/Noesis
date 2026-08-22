import asyncio
import json
import websockets
import numpy as np
import os
from aiohttp import web
from faster_whisper import WhisperModel
from llm_client import ask_llm, text_to_speech
import scene_cache

whisper = WhisperModel(
    os.getenv("WHISPER_MODEL", "small"),
    device="cpu",
    compute_type="int8",
    download_root="/app/models"
)

async def handle(websocket):
    print("[Noesis] Client connected")
    audio_buffer = bytearray()

    # Rattrape tout événement de scène perdu pendant une éventuelle coupure :
    # Unity répond en republiant un snapshot complet (cf. NoesisVoice.Start
    # et TryHandleControlMessage côté C#).
    await websocket.send(json.dumps({"type": "request_snapshot"}))

    async for message in websocket:
        # Texte = événement de scène JSON poussé par Unity (spawn/destroy/
        # update/snapshot) ; jamais de trafic audio en texte.
        if isinstance(message, str):
            try:
                scene_cache.apply_event(json.loads(message))
            except Exception as e:
                print(f"[Noesis] Événement de scène invalide: {e}")
            continue

        if message == b"END":
            audio_np = np.frombuffer(bytes(audio_buffer), dtype=np.float32)
            vocabulary = ", ".join(scene_cache.vocabulary_names())
            segments, _ = whisper.transcribe(
                audio_np,
                language="fr",
                initial_prompt=vocabulary or None,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
                condition_on_previous_text=False,
            )
            transcript = " ".join(s.text for s in segments)
            print(f"[Noesis] Transcribed: {transcript}")

            async def send_turn(text, audio):
                await websocket.send(text)         # texte
                await websocket.send(audio)        # binaire WAV
                await websocket.send("END_AUDIO")  # texte, pas bytes

            # Sur une action réelle (move_object/interact/place_object_near),
            # ask_llm envoie d'abord un accusé de réception ("D'accord, je
            # vais...") via send_turn dès que le plan est prêt, sans attendre
            # que l'action Unity (potentiellement bloquante, jusqu'à 30s)
            # soit terminée. La confirmation finale (succès ou échec réel)
            # arrive ensuite comme un second texte/audio/END_AUDIO.
            try:
                reply, audio = await ask_llm(transcript, on_ack=send_turn)
            except Exception as e:
                # Filet de dernier recours : sans lui, une exception ici tue
                # ce handler WS en silence — ni réponse, ni audio, rien côté
                # Unity. ask_llm catche déjà les erreurs API connues ; ceci ne
                # couvre que l'imprévu.
                print(f"[Noesis] Erreur inattendue dans ask_llm: {e}")
                reply = "Désolé, une erreur est survenue."
                audio = text_to_speech(reply)
            await send_turn(reply, audio)

            audio_buffer.clear()
        else:
            audio_buffer.extend(message)


async def handle_resolve(request):
    payload = await request.json()
    return web.json_response(scene_cache.resolve(payload.get("names") or []))


async def handle_resolve_type(request):
    payload = await request.json()
    names = payload.get("names") or []
    return web.json_response(scene_cache.resolve_by_type(names[0]) if names else [])


async def handle_idle_agents(request):
    return web.json_response(scene_cache.idle_agent_names())


async def handle_vocabulary(request):
    return web.json_response(scene_cache.vocabulary_names())


async def start_cache_http_server():
    """Sert en HTTP (port 9091) le cache RAM alimenté par les événements WS
    d'Unity — remplace les appels que noesis-mcp faisait avant directement à
    Unity pour /scene/resolve, /scene/resolve-type, /scene/agents/idle et
    /scene/vocabulary."""
    app = web.Application()
    app.add_routes([
        web.post("/resolve", handle_resolve),
        web.post("/resolve-type", handle_resolve_type),
        web.get("/agents/idle", handle_idle_agents),
        web.get("/vocabulary", handle_vocabulary),
    ])
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 9091)
    await site.start()
    print("[Noesis] Scene cache HTTP on :9091")


async def main():
    await start_cache_http_server()
    async with websockets.serve(handle, "0.0.0.0", 9090):
        print("[Noesis] Whisper server on :9090")
        await asyncio.Future()

asyncio.run(main())