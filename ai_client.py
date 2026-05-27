# GLOBALS: call_groq_json, call_gemini_json, extract_json_object, groq_budget_status
import json
import time
from collections import deque
from typing import Any, Dict, Optional

# Make Gemini optional
try:
    import google.generativeai as genai
    HAS_GEMINI = True
except ImportError:
    HAS_GEMINI = False

from groq import Groq
import runtime
from config import (
    GROQ_MIN_DELAY,
    MODEL_FAST,
    AI_GROQ_MAX_CALLS_PER_HOUR,
    AI_GROQ_MAX_CALLS_PER_DAY,
    GROQ_API_KEYS,
    GEMINI_API_KEY,
    log,
)
from utils import _fmt_exc

_CALL_TIMES = deque()
_LAST_STATUS = {
    "ok": True,
    "purpose": None,
    "model": None,
    "error": "",
    "prompt_chars": 0,
    "ts": None,
}

if GEMINI_API_KEY and HAS_GEMINI:
    genai.configure(api_key=GEMINI_API_KEY)

_groq_clients = [Groq(api_key=k) for k in GROQ_API_KEYS if k]
_current_groq_idx = 0

def _get_groq_client():
    global _current_groq_idx
    if not _groq_clients:
        raise RuntimeError("No GROQ_API_KEYS configured in .env")
    client = _groq_clients[_current_groq_idx]
    _current_groq_idx = (_current_groq_idx + 1) % len(_groq_clients)
    return client

def extract_json_object(raw: str) -> Dict[str, Any]:
    if not raw:
        raise ValueError("empty AI response")

    cleaned = raw.replace("```json", "").replace("```", "").strip()
    try:
        obj = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise
        obj = json.loads(cleaned[start:end + 1])

    if not isinstance(obj, dict):
        raise ValueError("AI response JSON is not an object")
    return obj

def _set_status(*, ok: bool, purpose: str, model: str, prompt_chars: int = 0, error: str = ""):
    _LAST_STATUS.update({
        "ok": ok,
        "purpose": purpose,
        "model": model,
        "error": (error or "")[:500],
        "prompt_chars": prompt_chars,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
    })

def _throttle():
    dt = time.time() - runtime._last_groq_call
    if dt < GROQ_MIN_DELAY:
        time.sleep(GROQ_MIN_DELAY - dt)

def _budget_allowed() -> bool:
    now = time.time()
    day_ago = now - 86400
    while _CALL_TIMES and _CALL_TIMES[0] < day_ago:
        _CALL_TIMES.popleft()

    hour_count = sum(1 for t in _CALL_TIMES if t >= now - 3600)
    day_count = len(_CALL_TIMES)

    if AI_GROQ_MAX_CALLS_PER_HOUR > 0 and hour_count >= AI_GROQ_MAX_CALLS_PER_HOUR:
        return False
    if AI_GROQ_MAX_CALLS_PER_DAY > 0 and day_count >= AI_GROQ_MAX_CALLS_PER_DAY:
        return False
    return True

def _record_call():
    _CALL_TIMES.append(time.time())

def groq_budget_status() -> dict:
    now = time.time()
    return {
        "hour_used": sum(1 for t in _CALL_TIMES if t >= now - 3600),
        "hour_limit": AI_GROQ_MAX_CALLS_PER_HOUR,
        "day_used": sum(1 for t in _CALL_TIMES if t >= now - 86400),
        "day_limit": AI_GROQ_MAX_CALLS_PER_DAY,
        "last": dict(_LAST_STATUS),
    }

def call_groq_json(
    prompt: str,
    *,
    model: Optional[str] = None,
    max_tokens: int = 700,
    temperature: float = 0.1,
    fallback: Optional[Dict[str, Any]] = None,
    purpose: str = "ai_json",
) -> Dict[str, Any]:
    fallback = dict(fallback or {})
    used_model = model or MODEL_FAST
    prompt_chars = len(prompt or "")
    try:
        if not _budget_allowed():
            status = groq_budget_status()
            log.warning("Groq %s skipped: budget limit reached %s", purpose, status)
            out = dict(fallback)
            out["_budget_skipped"] = True
            out["_error"] = "Groq budget limit reached"
            _set_status(ok=False, purpose=purpose, model=used_model, prompt_chars=prompt_chars, error=out["_error"])
            return out

        if prompt_chars > 30000:
            log.warning("Groq prompt is large (%d chars)", prompt_chars)

        _throttle()
        _record_call()
        request = dict(
            model=used_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                                                "You are a disciplined financial analysis assistant for Egyptian Exchange data. "
                        "Return ONLY valid JSON object. No markdown, no prose outside JSON. "
                        "Do not invent facts. If data is missing, state uncertainty inside JSON fields. "
                        "All numeric score/confidence fields must be meaningful integers, not zero unless truly no data. "
                        "CRITICAL: Never use double quotes inside string values. Use single quotes or no quotes instead." 
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        try:
            client = _get_groq_client()
            c = client.chat.completions.create(**request)
        except TypeError:
            request.pop("response_format", None)
            c = client.chat.completions.create(**request)
        except Exception as e:
            # If rate limit hit, it naturally bubbles up to be caught
            raise e
            
        runtime._last_groq_call = time.time()
        raw = c.choices[0].message.content or ""
        parsed = extract_json_object(raw)
        _set_status(ok=True, purpose=purpose, model=used_model, prompt_chars=prompt_chars)
        return parsed
    except Exception as e:
        runtime._last_groq_call = time.time()
        err = _fmt_exc(e)
        log.warning("Groq %s failed: %s", purpose, err)
        out = dict(fallback)
        out["_error"] = err
        _set_status(ok=False, purpose=purpose, model=used_model, prompt_chars=prompt_chars, error=err)
        return out

def call_gemini_json(
    prompt: str,
    *,
    model: str = "gemini-2.5-flash",
    temperature: float = 0.1,
    fallback: Optional[Dict[str, Any]] = None,
    purpose: str = "gemini_json",
) -> Dict[str, Any]:
    fallback = dict(fallback or {})
    try:
        if not HAS_GEMINI:
            raise ValueError("google-generativeai is not installed.")
        if not GEMINI_API_KEY:
            raise ValueError("GEMINI_API_KEY is not set.")
        
        log.info("Calling Gemini for %s...", purpose)
        generation_config = genai.types.GenerationConfig(
            temperature=temperature,
            response_mime_type="application/json",
        )
        m = genai.GenerativeModel(
            model,
            system_instruction="Return ONLY valid JSON object. No markdown, no prose outside JSON."
        )
        response = m.generate_content(
            prompt,
            generation_config=generation_config
        )
        raw = response.text or ""
        parsed = extract_json_object(raw)
        _set_status(ok=True, purpose=purpose, model=model, prompt_chars=len(prompt))
        return parsed
    except Exception as e:
        err = _fmt_exc(e)
        log.warning("Gemini %s failed: %s", purpose, err)
        out = dict(fallback)
        out["_error"] = err
        _set_status(ok=False, purpose=purpose, model=model, prompt_chars=len(prompt), error=err)
        return out


