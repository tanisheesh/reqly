"""Parsing environment variables into typed values, for config.Settings."""

from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit

_logger = logging.getLogger("reqly.collector")


def https_or_local(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))


def env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def positive_or_none(raw: str) -> float | None:
    try:
        value = float(raw)
    except ValueError:
        _logger.warning("ignoring non-numeric value %r, using the default", raw)
        return 1.0
    return value if value > 0 else None


def status_codes(raw: str) -> tuple[int, ...]:
    codes = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit() and 400 <= int(part) <= 499:
            codes.append(int(part))
        elif part:
            _logger.warning("ignoring %r in CLIENT_ERROR_ALERT_STATUSES (4xx codes only)", part)
    return tuple(codes)


def database_url_from_env() -> str:
    """DATABASE_URL, else one built from the libpq variables (PGHOST, PGPORT,
    PGUSER, PGPASSWORD, PGDATABASE) that platform templates hand out, else
    the local default."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    host = os.environ.get("PGHOST")
    if not host:
        return "postgresql://reqly:localdev@localhost:5432/reqly"
    from urllib.parse import quote

    user = quote(os.environ.get("PGUSER", "reqly"), safe="")
    password = os.environ.get("PGPASSWORD")
    auth = f"{user}:{quote(password, safe='')}" if password else user
    query = f"?sslmode={os.environ['PGSSLMODE']}" if os.environ.get("PGSSLMODE") else ""
    return f"postgresql://{auth}@{host}:{os.environ.get('PGPORT', '5432')}/{quote(os.environ.get('PGDATABASE', 'reqly'), safe='')}{query}"


GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENAI_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_LLM_MODEL = "openai/gpt-oss-120b"


def llm_from_env() -> tuple[str | None, str | None, str]:
    """(base_url, api_key, model) of the OpenAI-compatible LLM; base_url is
    None when none is configured. LLM_BASE_URL picks any provider (Ollama
    needs no key); LLM_API_KEY alone means OpenAI; GROQ_API_KEY alone means
    Groq, as before 0.13. The Groq key only ever goes to Groq."""
    base_url = os.environ.get("LLM_BASE_URL") or None
    api_key = os.environ.get("LLM_API_KEY") or None
    groq_key = os.environ.get("GROQ_API_KEY") or None
    if base_url is None and api_key:
        base_url = OPENAI_BASE_URL
    elif base_url is None and groq_key:
        base_url, api_key = GROQ_BASE_URL, groq_key
    model = os.environ.get("LLM_MODEL") or os.environ.get("GROQ_MODEL") or None
    if model is None:
        if base_url and base_url.rstrip("/") != GROQ_BASE_URL:
            _logger.warning("LLM_MODEL is not set; using %r, which %s may not serve", _DEFAULT_LLM_MODEL, base_url)
        model = _DEFAULT_LLM_MODEL
    return (base_url.rstrip("/") if base_url else None), api_key, model
