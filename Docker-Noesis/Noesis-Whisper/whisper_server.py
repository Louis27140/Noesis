import asyncio
import websockets
import numpy as np
import os
import requests
from faster_whisper import WhisperModel
from llm_client import ask_llm

UNITY_BASE = "http://host.docker.internal:8080"

def get_scene_vocabulary():
    try:
        names = requests.get(f"{UNITY_BASE}/scene/vocabulary", timeout=0.5).json()
        return ", ".join(names) if names else None
    except Exception:
        return None

whisper = WhisperModel(
    os.getenv("WHISPER_MODEL", "small"),
    device="cpu",
    compute_type="int8",
    download_root="/app/models"
)

async def handle(websocket):
    print("[Noesis] Client connected")
    audio_buffer = bytearray()

    async for message in websocket:
        if message == b"END":
            audio_np = np.frombuffer(bytes(audio_buffer), dtype=np.float32)
            segments, _ = whisper.transcribe(
                audio_np,
                language="fr",
                initial_prompt=get_scene_vocabulary(),
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
                condition_on_previous_text=False,
            )
            transcript = " ".join(s.text for s in segments)
            print(f"[Noesis] Transcribed: {transcript}")

            reply, audio = await ask_llm(transcript)

            await websocket.send(reply)        # texte
            await websocket.send(audio)        # binaire WAV
            await websocket.send("END_AUDIO")  # texte, pas bytes

            audio_buffer.clear()
        else:
            audio_buffer.extend(message)

async def main():
    async with websockets.serve(handle, "0.0.0.0", 9090):
        print("[Noesis] Whisper server on :9090")
        await asyncio.Future()

asyncio.run(main())