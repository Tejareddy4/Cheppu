"""One shared HTTP client for the voice loop.

A bare httpx.post opens a new TCP + TLS connection every call (often 150-400 ms from India to Google or Sarvam).
Reusing one client keeps connections alive between turns, so each STT, LLM and TTS call skips that handshake.
httpx.Client is thread-safe, so the request threads and the TTS worker threads can share it."""
import threading

import httpx

_client: httpx.Client | None = None
_lock = threading.Lock()


def client() -> httpx.Client:
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                _client = httpx.Client(
                    limits=httpx.Limits(max_connections=32, max_keepalive_connections=16, keepalive_expiry=120),
                    timeout=30,
                )
    return _client


def post(url: str, **kw) -> httpx.Response:
    return client().post(url, **kw)


def get(url: str, **kw) -> httpx.Response:
    return client().get(url, **kw)
