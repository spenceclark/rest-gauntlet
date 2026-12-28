"""Keyword search over operations, for strategies B to D. Frozen: see docs/discovery.md.

BM25F with its usual constants. Everything it knows comes from the document: no synonyms and no
boosts for particular words.
"""

import math
import re
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .openapi import OpenApiReader

FIELD_WEIGHTS = {"name": 4.0, "description": 2.0, "parameters": 2.0, "response": 1.0}
RESULT_LIMIT = 10
_K1 = 1.2
_B = 0.75

# "SKUs" gives "SKU" and a stray "s", as does "part's". Stopwords drop the "s".
_WORD = re.compile(r"[A-Z]{2,}(?=s?(?![a-z]))|[A-Z]?[a-z]+|[A-Z]|[0-9]+")
_STOPWORDS = frozenset(
    {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "how", "in", "is", "it", "of"}
    | {"on", "or", "s", "that", "the", "this", "to", "what", "which", "with"}
)


def tokenise(text: str) -> list[str]:
    """Splits on punctuation, camelCase and digits. Lower case, singular, no stopwords."""
    words = (word.lower() for word in _WORD.findall(text))
    return [_singular(word) for word in words if word not in _STOPWORDS]


def _singular(word: str) -> str:
    if len(word) <= 3 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "ches", "shes", "xes")):
        return word[:-2]
    return word[:-1]


@dataclass(frozen=True)
class SearchResults:
    matches: int
    operation_ids: tuple[str, ...]


class OperationIndex:
    def __init__(self, reader: OpenApiReader) -> None:
        self._ids = tuple(op.operation_id for op in reader.operations)
        fields = [_fields(reader, id_) for id_ in self._ids]
        average = {
            name: sum(len(entry[name]) for entry in fields) / len(fields) or 1.0
            for name in FIELD_WEIGHTS
        }
        self._weights = [_term_weights(entry, average) for entry in fields]
        self._found_in = Counter(term for weights in self._weights for term in weights)

    def search(self, query: str) -> SearchResults:
        """Best first. Equal scores keep the order of the operation manifest."""
        terms = list(dict.fromkeys(tokenise(query)))
        scores = [self._score(terms, weights) for weights in self._weights]
        ranked = sorted((-score, i) for i, score in enumerate(scores) if score > 0)
        top = tuple(self._ids[i] for _, i in ranked[:RESULT_LIMIT])
        return SearchResults(matches=len(ranked), operation_ids=top)

    def _score(self, terms: Sequence[str], weights: dict[str, float]) -> float:
        total = 0.0
        for term in terms:
            if weight := weights.get(term):
                n = self._found_in[term]
                rarity = math.log(1 + (len(self._ids) - n + 0.5) / (n + 0.5))
                total += rarity * weight * (_K1 + 1) / (weight + _K1)
        # Rounded so that tiny platform differences in log() cannot reorder ties.
        return round(total, 9)


def _term_weights(fields: dict[str, list[str]], average: dict[str, float]) -> dict[str, float]:
    weights: dict[str, float] = {}
    for name, tokens in fields.items():
        scale = FIELD_WEIGHTS[name] / (1 - _B + _B * len(tokens) / average[name])
        for term, count in Counter(tokens).items():
            weights[term] = weights.get(term, 0.0) + count * scale
    return weights


def _fields(reader: OpenApiReader, operation_id: str) -> dict[str, list[str]]:
    operation = reader.operation(operation_id)
    item = reader.get(operation_id)
    schemas = reader.response_schemas(operation_id)
    texts: dict[str, list[str]] = {
        "name": [operation_id, operation.path, operation.tag, *schemas[-1:]],
        "description": [item.get("summary", ""), item.get("description", "")],
        "parameters": [
            text
            for parameter in item.get("parameters", [])
            for text in (parameter["name"], parameter.get("description", ""))
        ],
        "response": [text for name in schemas[-1:] for text in _property_texts(reader, name)],
    }
    return {name: tokenise(" ".join(parts)) for name, parts in texts.items()}


def _property_texts(reader: OpenApiReader, schema: str) -> Iterator[str]:
    for name, value in reader.schema(schema).get("properties", {}).items():
        yield name
        yield value.get("title", "")
        yield value.get("description", "")
