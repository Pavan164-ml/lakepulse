"""Configuration loading.

One YAML file (conf/config.yml) holds every setting. Values can be overridden by
job parameters (``overrides``) or environment variables named ``PULSELAKE_<SECTION>_<KEY>``,
for example ``PULSELAKE_STORAGE_CATALOG=workspace``.
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "conf" / "config.yml"


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        elif value is not None:
            out[key] = value
    return out


def _coerce(value: str) -> Any:
    lowered = value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"null", "none", ""}:
        return None
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            pass
    return value


def _env_overrides(data: dict) -> dict:
    out: dict = {}
    for section, values in data.items():
        if not isinstance(values, dict):
            continue
        for key in values:
            env_name = f"PULSELAKE_{section}_{key}".upper()
            if env_name in os.environ:
                out.setdefault(section, {})[key] = _coerce(os.environ[env_name])
    return out


class Config:
    """Thin wrapper around the settings dict with helpers for names and paths."""

    def __init__(self, data: dict):
        self.data = data

    # ---- loading -------------------------------------------------------
    @classmethod
    def load(cls, path: str | os.PathLike | None = None, overrides: dict | None = None) -> "Config":
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        data = _deep_merge(data, _env_overrides(data))
        data = _deep_merge(data, overrides or {})
        return cls(data)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    # ---- names ---------------------------------------------------------
    @property
    def catalog(self) -> str:
        return self.data["storage"]["catalog"]

    @property
    def schema(self) -> str:
        return self.data["storage"]["schema"]

    @property
    def namespace(self) -> str:
        """``catalog.schema``, or just ``schema`` when catalog is empty (local tests)."""
        return f"{self.catalog}.{self.schema}" if self.catalog else self.schema

    def table(self, name: str) -> str:
        return f"{self.namespace}.{name}"

    # ---- paths ---------------------------------------------------------
    def volume_path(self, volume_key: str = "raw_volume", *parts: str) -> str:
        root = self.get("storage.volume_root")  # set in tests to a local folder
        volume = self.data["storage"][volume_key]
        base = f"{root}/{volume}" if root else f"/Volumes/{self.catalog}/{self.schema}/{volume}"
        return "/".join([base, *parts]) if parts else base

    def raw_path(self, key: str) -> str:
        return self.volume_path("raw_volume", self.data["ingest"][key])

    @property
    def reports_path(self) -> str:
        return self.volume_path("reports_volume")


def parse_job_args(argv: list[str] | None = None) -> tuple[Config, dict]:
    """Common CLI parsing for job entry points.

    Accepts ``--config``, ``--catalog``, ``--schema`` and ``--warehouse-id``,
    plus any ``--key value`` pairs, which are returned as extras.
    """
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=None)
    parser.add_argument("--catalog", default=None)
    parser.add_argument("--schema", default=None)
    parser.add_argument("--llm-endpoint", default=None)
    args, rest = parser.parse_known_args(argv)
    extras: dict = {}
    it = iter(rest)
    for token in it:
        if token.startswith("--"):
            extras[token[2:].replace("-", "_")] = next(it, None)
    overrides = {"storage": {"catalog": args.catalog, "schema": args.schema},
                 "llm": {"endpoint": args.llm_endpoint}}
    return Config.load(args.config, overrides), extras
