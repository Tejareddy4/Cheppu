"""One shared HTTP client for the voice loop.

A bare httpx.post opens a new TCP + TLS connection every call (often 150-400 ms from India to Google or Sarvam).
Reusing one client keeps connections alive between turns, so each STT, LLM and TTS call skips that handshake.
httpx.Client is thread-safe, so the request threads and the TTS worker threads can share it."""
import logging
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextvars import copy_context
from typing import TypeVar

import httpx

from app import config

log = logging.getLogger("cheppu.http")
T = TypeVar("T")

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


_pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="provider")


def first_good(task: str, providers: list[str], call: Callable[[str], T], patience: float) -> T:
    """The first provider's answer, with the others as backup. A provider that fails hands over at once. One that is still
    silent after `patience` seconds keeps running while the next one starts, and the first good answer wins: a slow
    provider costs the person a moment, not its whole timeout. An outage puts that provider on a short pause; one badly formed answer does not."""
    waiting, running = list(providers), {}
    err: Exception = RuntimeError(f"no {task} provider is ready")

    def failed(provider: str, e: Exception) -> None:
        if not isinstance(e, ValueError):  # ValueError: it answered, but not in the form we asked for. Fine again next turn
            config.provider_failed(task, provider, e)
        log.warning("%s via %s failed (%s); using the next provider", task, provider, type(e).__name__)

    def late(provider: str, job: Future) -> None:  # lost the race: only its failure matters
        if e := job.exception():
            failed(provider, e)

    while waiting or running:
        if waiting:
            provider = waiting.pop(0)
            running[_pool.submit(copy_context().run, call, provider)] = provider
        done, _ = wait(running, timeout=patience if waiting else None, return_when=FIRST_COMPLETED)
        good = None
        for job in done:
            provider = running.pop(job)
            if e := job.exception():
                err = e
                failed(provider, e)
            else:
                good = good or job
        if good:
            for job, provider in running.items():
                job.add_done_callback(lambda j, p=provider: late(p, j))
            return good.result()
    raise err
