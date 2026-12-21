"""The free-text detector layer: which one runs, chosen by name.

  gliner         the optional English NER model (pip install "veil-proxy[ner]")
  ru             Russian rules, morphology and NER (pip install "veil-proxy[ru]")
  module:Class   any class with find(text) -> list[Span]

Chosen by `--detector`, else $VEIL_DETECTOR, else "detector" in config.json; `--ner` means gliner.
"""

from __future__ import annotations

import importlib
import os

BUILTIN = {"gliner": ("veil.ner", "GlinerDetector"), "ner": ("veil.ner", "GlinerDetector"),
           "ru": ("veil.ru.detector", "RuDetector")}


def configured(cli: str | None = None, ner: bool = False, config: dict | None = None) -> str | None:
    if cli:
        return cli
    if ner:
        return "gliner"
    return os.environ.get("VEIL_DETECTOR") or (config or {}).get("detector") or None


def load(spec: str):
    module, _, name = spec.partition(":")
    if spec in BUILTIN:
        module, name = BUILTIN[spec]
    if not module or not name:
        raise SystemExit(f"veil: unknown detector {spec!r}: use gliner, ru or module:Class")
    try:
        cls = getattr(importlib.import_module(module), name)
    except ImportError as e:
        extra = {"veil.ner": "ner", "veil.ru.detector": "ru"}.get(module)
        hint = f' (pip install "veil-proxy[{extra}]")' if extra else ""
        raise SystemExit(f"veil: detector {spec!r} needs a missing package: {e.name}{hint}")
    return cls()
