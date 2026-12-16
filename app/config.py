import os
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
_env = {**dotenv_values(ROOT / ".env"), **os.environ}
GROQ_MODEL = _env.get("GROQ_MODEL") or "openai/gpt-oss-20b"


def groq_api_key():
    key = _env.get("GROQ_API_KEY") or _env.get("grokapikey")
    if not key:
        raise RuntimeError("Set GROQ_API_KEY on the server")
    return key


def nvidia_api_key():
    key = _env.get("NVIDIA_API_KEY") or _env.get("nvidia")
    if not key:
        raise RuntimeError("NVIDIA key missing")
    return key
