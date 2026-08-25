# Verba — Voice Assistant

A voice assistant with a FastAPI backend and a vanilla HTML/CSS/JS frontend.
**No API keys required** — everything runs locally or through free, keyless services.

Pipeline: browser mic → faster-whisper (speech-to-text, local) → Ollama (chat, local LLM) → pyttsx3 (speech out, fully offline).

## Prerequisites

1. **Python 3.10+**
2. **[Ollama](https://ollama.com/download)** installed and running, with a model pulled:
   ```bash
   ollama pull llama3.2
   ollama serve        # leave this running in its own terminal
   ```
   Swap `llama3.2` for any model you have space for (`phi3`, `mistral`, `qwen2.5`, etc.) —
   just update `VERBA_CHAT_MODEL` in `.env` to match.

## Setup

```bash
cd verba
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # defaults work out of the box — no keys to add
```

## Run

```bash
uvicorn server:app --reload
```

Open **http://localhost:8000**. Press and hold the orb to talk, or type a message and hit send.
Microphone access requires either `localhost` or HTTPS — both work for local dev.

First request will be slower: faster-whisper downloads its model weights (a few hundred MB,
cached after that) and Ollama loads the model into memory.

## Project structure

```
verba/
├── server.py          # FastAPI app: /api/speech-to-text, /api/chat, /api/text-to-speech
├── static/
│   ├── index.html
│   ├── style.css
│   └── script.js
├── requirements.txt
├── .env.example
└── README.md
```

## Notes

- **Speech-to-text**: `faster-whisper` runs entirely on your machine (CPU by default). Bump
  `VERBA_WHISPER_MODEL` to `small` or `medium` for better accuracy at the cost of speed, or
  set `VERBA_WHISPER_DEVICE=cuda` if you have an NVIDIA GPU.
- **Chat**: talks to a local Ollama server over HTTP — nothing leaves your machine. If
  `/api/chat` errors with a connection failure, Ollama isn't running (`ollama serve`) or the
  model isn't pulled (`ollama pull llama3.2`).
- **Text-to-speech**: `pyttsx3` uses your OS's built-in voices (SAPI5 on Windows, NSSpeechSynthesizer
  on macOS, espeak on Linux) — fully offline, no account, no network call, so nothing to break.
  Audio quality is more robotic than a neural voice, but it's reliable. List the voices available
  on your machine and their index:
  ```python
  import pyttsx3
  for i, v in enumerate(pyttsx3.init().getProperty("voices")):
      print(i, v.name, v.id)
  ```
  Set `VERBA_TTS_VOICE_INDEX` to the index you want (0 is the OS default) and `VERBA_TTS_RATE`
  to adjust speaking speed.
- The frontend keeps a rolling chat history client-side and resends it with each turn — no
  server-side session storage.
- To deploy: any host that runs a standard ASGI app works, but Ollama needs to run alongside
  it (or point `OLLAMA_HOST` at a remote Ollama instance), and `pyttsx3` needs the host OS to
  have voices installed — this stack is built for local/dev use first.
