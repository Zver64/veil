"""Free-text detector for Russian: rules, morphology, name fields and Natasha NER.

Plugged into veil as its free-text layer (`veil proxy --detector ru`). Runs on CPU with
bundled models, no download and no torch: ~340 MB of memory, ~150k characters/s.
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict

from ..detect import Span
from . import names, rules
from .morph import person_key

# Harness-injected instructions (Claude Code system reminders) are not user data.
SKIP_BLOCKS = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
NER_KINDS = {"PER": "name", "ORG": "company"}
# Organisations the NER sees in developer text that are not the client's data.
ORG_ALLOW = {"claude", "anthropic", "openai", "github", "gitlab", "google", "яндекс", "yandex", "microsoft",
             "postgres", "postgresql", "redis", "docker", "kubernetes", "python", "node", "nginx", "sentry",
             "jira", "slack", "telegram", "сбер", "сбербанк", "тинькофф", "т-банк", "втб", "альфа-банк"}


def person_group(value: str) -> str:
    """Every case form of one name gets one group, so the vault gives them one code
    (First_Ab12 Last_Ab12, First_Ab12_2 ...) and the model sees one person."""
    return "ru-person\x00" + person_key(value)


class RuDetector:
    def __init__(self, ner: bool = True, cache_size: int = 20_000):
        self._tagger = None
        if ner:
            from natasha import NewsEmbedding, NewsNERTagger
            self._tagger = NewsNERTagger(NewsEmbedding())
        # agent histories are re-sent every turn: cache by text (also keeps redaction stable)
        self._cache: OrderedDict[str, list[Span]] = OrderedDict()
        self._cache_size = cache_size

    def _find(self, text: str) -> list[tuple[int, int, str]]:
        found = rules.find(text) + names.morph_names(text) + names.key_values(text) + names.latin_names(text)
        if self._tagger is not None and re.search(r"[А-ЯЁа-яё]", text):
            for s, e, t in self._tagger(text).spans:
                kind = NER_KINDS.get(t)
                if kind and not (kind == "company" and text[s:e].lower().strip("«»\"' ") in ORG_ALLOW):
                    found.append((s, e, kind))
        skip = [(m.start(), m.end()) for m in SKIP_BLOCKS.finditer(text)]
        return [(s, e, k) for s, e, k in found if text[s:e].strip() and not any(a <= s < b for a, b in skip)]

    def find(self, text: str) -> list[Span]:
        key = hashlib.sha256(text.encode()).hexdigest()
        hit = self._cache.get(key)
        if hit is None:
            hit = []
            for s, e, kind in self._find(text):
                value = text[s:e]
                group = person_group(value) if kind == "name" and re.search(r"[А-ЯЁа-яё]", value) else None
                hit.append(Span(s, e, kind, value, group, priority=-1))
            self._cache[key] = hit
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(key)
        return list(hit)
