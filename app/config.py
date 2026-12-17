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


def public_origin(value):
    """Allow one explicit HTTPS origin for a TLS-terminating proxy."""
    import re
    from urllib.parse import urlsplit
    origin = value.strip().rstrip("/").lower()
    if origin:
        parsed = urlsplit(origin)
        if not re.fullmatch(r"https://[a-z0-9.-]+(?::[0-9]{1,5})?", origin) or not parsed.hostname or parsed.port == 0:
            raise ValueError("PUBLIC_ORIGIN must be an HTTPS origin without a path")
    return origin


PUBLIC_ORIGIN = public_origin(_env.get("PUBLIC_ORIGIN") or "")
