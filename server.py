"""
Verba — FastAPI backend for a voice assistant. Fully local / no API key required.

Pipeline: audio in -> faster-whisper (speech-to-text, runs locally on CPU/GPU)
          -> Ollama (chat, local LLM server)
          -> pyttsx3 (speech-to-speech out — fully offline, uses OS voices)
"""

import asyncio
import io
import logging
import os
import tempfile

import httpx
import pyttsx3
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel
from pydantic import BaseModel

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("verba")

app = FastAPI(title="Verba Voice Assistant")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# --- Config ------------------------------------------------------------------

WHISPER_MODEL_SIZE = os.getenv("VERBA_WHISPER_MODEL", "base")     # tiny/base/small/medium
WHISPER_DEVICE = os.getenv("VERBA_WHISPER_DEVICE", "cpu")         # cpu or cuda
WHISPER_COMPUTE_TYPE = os.getenv("VERBA_WHISPER_COMPUTE", "int8")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("VERBA_CHAT_MODEL", "llama3.2")

TTS_VOICE_INDEX = int(os.getenv("VERBA_TTS_VOICE_INDEX", "0"))  # index into pyttsx3's available voices
TTS_RATE = int(os.getenv("VERBA_TTS_RATE", "180"))               # words per minute

SYSTEM_PROMPT = (
    "You are Verba, a concise, friendly voice assistant. Keep replies short "
    "and conversational since they will be read aloud — 1-3 sentences unless "
    "the user asks for detail."
)

# Loaded once at startup. First run downloads weights from Hugging Face
# (cached locally after that) — no API key needed, just internet the first time.
logger.info("Loading Whisper model '%s' on %s...", WHISPER_MODEL_SIZE, WHISPER_DEVICE)
whisper_model = WhisperModel(WHISPER_MODEL_SIZE, device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE_TYPE)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[ChatMessage] = []


class ChatResponse(BaseModel):
    reply: str


class SpeechRequest(BaseModel):
    text: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
async def health() -> dict:
    """Reports whether the local Ollama server is reachable, since that's the
    dependency most likely to be down (unlike Whisper/pyttsx3, which are
    in-process and need no running service)."""
    ollama_ok = True
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            await client.get(f"{OLLAMA_HOST}/api/tags")
    except Exception:
        ollama_ok = False
    return {"status": "ok", "ollama_reachable": ollama_ok}


@app.post("/api/speech-to-text")
async def speech_to_text(audio: UploadFile = File(...)) -> dict:
    """Transcribe an uploaded audio clip locally with faster-whisper."""
    try:
        audio_bytes = await audio.read()
        # faster-whisper decodes via PyAV, which needs a real file to sniff the
        # container format — write the upload to a temp file first.
        suffix = os.path.splitext(audio.filename or "speech.webm")[1] or ".webm"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name

        try:
            segments, _info = whisper_model.transcribe(tmp_path, beam_size=5)
            text = " ".join(segment.text.strip() for segment in segments).strip()
        finally:
            os.remove(tmp_path)

        return {"text": text}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Transcription failed")
        raise HTTPException(status_code=502, detail=f"Transcription failed: {exc}") from exc


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    """Send the user's message (plus rolling history) to a local Ollama model."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [{"role": m.role, "content": m.content} for m in request.history]
    messages.append({"role": "user", "content": request.message})

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{OLLAMA_HOST}/api/chat",
                json={"model": OLLAMA_MODEL, "messages": messages, "stream": False},
            )
            response.raise_for_status()
            data = response.json()
            reply = data.get("message", {}).get("content", "").strip()
            return ChatResponse(reply=reply or "I didn't catch a response — try again.")
    except httpx.ConnectError as exc:
        raise HTTPException(
            status_code=502,
            detail=(
                f"Can't reach Ollama at {OLLAMA_HOST}. Is it running? Start it "
                f"with `ollama serve` and make sure you've pulled the model: "
                f"`ollama pull {OLLAMA_MODEL}`."
            ),
        ) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Chat completion failed")
        raise HTTPException(status_code=502, detail=f"Chat failed: {exc}") from exc


def _synthesize_wav(text: str, out_path: str) -> None:
    """Runs on a worker thread — pyttsx3 is synchronous and blocks on its
    own event loop, so it can't be awaited directly from an async route."""
    engine = pyttsx3.init()
    voices = engine.getProperty("voices")
    if voices and 0 <= TTS_VOICE_INDEX < len(voices):
        engine.setProperty("voice", voices[TTS_VOICE_INDEX].id)
    engine.setProperty("rate", TTS_RATE)
    engine.save_to_file(text, out_path)
    engine.runAndWait()
    engine.stop()


@app.post("/api/text-to-speech")
async def text_to_speech(request: SpeechRequest) -> StreamingResponse:
    """Convert text to speech offline with pyttsx3 (SAPI5 on Windows, no network call)."""
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name

        await asyncio.get_event_loop().run_in_executor(None, _synthesize_wav, request.text, tmp_path)

        with open(tmp_path, "rb") as f:
            audio_bytes = f.read()
        return StreamingResponse(io.BytesIO(audio_bytes), media_type="audio/wav")
    except Exception as exc:  # noqa: BLE001
        logger.exception("Speech synthesis failed")
        raise HTTPException(status_code=502, detail=f"Speech synthesis failed: {exc}") from exc
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
