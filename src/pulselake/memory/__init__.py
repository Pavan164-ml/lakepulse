"""Agent memory: conversations and long-term memories behind one interface."""
from __future__ import annotations

import logging

from pulselake.memory.base import Memory, MemoryStore, Turn, rank_memories  # noqa: F401

log = logging.getLogger(__name__)


def _make(backend: str, cfg, sql):
    if backend == "lakebase":
        from pulselake.memory.lakebase_store import LakebaseMemoryStore
        return LakebaseMemoryStore.from_config(cfg)
    if backend == "local":
        from pulselake.memory.local_store import LocalMemoryStore
        return LocalMemoryStore(cfg.get("memory.local_path") or ".local_memory.json")
    if backend == "delta":
        from pulselake.memory.delta_store import DeltaMemoryStore
        if sql is None:
            raise ValueError("The delta memory backend needs a SqlClient")
        return DeltaMemoryStore(sql, cfg)
    raise ValueError(f"Unknown memory backend: {backend}")


def build_store(cfg, sql=None, setup: bool = False) -> MemoryStore:
    """Pick the backend from ``memory.backend`` (default lakebase).

    If the main backend can't be reached (no Lakebase attached, network, auth), fall back to
    ``memory.fallback`` (default delta) so the app keeps working, and log why. The store that
    is returned has a ``backend_name`` attribute so the UI can show which one is in use.
    """
    backend = (cfg.get("memory.backend") or "lakebase").lower()
    fallback = (cfg.get("memory.fallback") or "delta").lower()
    try:
        store = _make(backend, cfg, sql)
        if setup:
            store.setup()
        else:
            store.ping()
        store.backend_name = backend
        return store
    except Exception as exc:  # noqa: BLE001 - any failure means "use the fallback"
        if fallback in ("", "none") or fallback == backend:
            raise
        log.warning("Memory backend %s unavailable (%s); using %s", backend, exc, fallback)
        store = _make(fallback, cfg, sql)
        if setup:
            store.setup()
        store.backend_name = fallback
        store.fallback_reason = f"{backend} unavailable: {type(exc).__name__}"
        return store
