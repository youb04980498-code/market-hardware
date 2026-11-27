"""Local LLM through Ollama (step 22b, ADR 0029). Deterministic options (temperature 0, fixed seed).

Circuit breaker: after a failure the LLM is skipped for COOL_DOWN_SECONDS, so a stopped Ollama costs one
timeout, not one per request (the assistant answers with its rules meanwhile).
"""
import threading
import time

import httpx

from market_common.common import env

COOL_DOWN_SECONDS = 30
_STATE = {'down_until': 0.0}
_LOCK = threading.Lock()


class LlmUnavailable(RuntimeError):
    pass


def settings():
    config = env()
    return {'url': config.get('OLLAMA_URL', 'http://127.0.0.1:11434'), 'model': config.get('OLLAMA_MODEL', 'qwen2.5:1.5b'),
            'timeout': float(config.get('OLLAMA_TIMEOUT_SECONDS', '90'))}


def chat(system, user, schema=None, max_tokens=400):
    """(text, seconds). `schema` asks Ollama for JSON matching it (structured output)."""
    with _LOCK:
        if time.monotonic() < _STATE['down_until']:
            raise LlmUnavailable('LLM_COOLING_DOWN')
    config = settings()
    body = {'model': config['model'], 'stream': False, 'options': {'temperature': 0, 'seed': 42, 'num_predict': max_tokens},
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
    if schema is not None:
        body['format'] = schema
    started = time.perf_counter()
    try:
        response = httpx.post(config['url'] + '/api/chat', json=body, trust_env=False,
                              timeout=httpx.Timeout(config['timeout'], connect=2))
        response.raise_for_status()
        return response.json()['message']['content'], time.perf_counter() - started
    except (httpx.HTTPError, ValueError, KeyError):
        with _LOCK:
            _STATE['down_until'] = time.monotonic() + COOL_DOWN_SECONDS
        raise LlmUnavailable('LLM_UNAVAILABLE') from None


def model():
    return settings()['model']
