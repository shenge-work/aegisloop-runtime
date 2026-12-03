"""Small deterministic BM25 index for skill descriptions.

English terms are lowercased words; CJK runs are indexed as character bigrams so
that a query and a description can share meaningful phrases without a segmenter.
No external model, no randomness, no locale dependence.
"""

import math
import re
from dataclasses import dataclass

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "with",
}
_CJK = re.compile(r"[\u4e00-\u9fff]+")


def tokenize(text: str) -> list[str]:
    text = text.lower()
    tokens: list[str] = []
    for match in re.finditer(r"[a-z0-9]+|[\u4e00-\u9fff]+", text):
        value = match.group(0)
        if _CJK.fullmatch(value):
            if len(value) == 1:
                tokens.append(value)
            else:
                tokens.extend(value[index : index + 2] for index in range(len(value) - 1))
        elif _WORD.fullmatch(value) and value not in _STOPWORDS:
            tokens.append(value)
    return tokens


@dataclass(frozen=True, slots=True)
class Bm25Hit:
    doc_id: str
    score: float
    matched: tuple[str, ...]


def rank(
    query: str,
    documents: dict[str, str],
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[Bm25Hit]:
    """Rank documents by BM25. Ties are resolved by document id, not insertion order."""

    query_terms = list(dict.fromkeys(tokenize(query)))
    if not query_terms or not documents:
        return []

    doc_tokens = {doc_id: tokenize(text) for doc_id, text in documents.items()}
    lengths = {doc_id: len(tokens) for doc_id, tokens in doc_tokens.items()}
    average = sum(lengths.values()) / max(1, len(lengths))
    total = len(documents)
    document_frequency = {
        term: sum(1 for tokens in doc_tokens.values() if term in tokens) for term in query_terms
    }
    idf = {
        term: math.log(1 + (total - frequency + 0.5) / (frequency + 0.5))
        for term, frequency in document_frequency.items()
    }

    hits: list[Bm25Hit] = []
    for doc_id, tokens in doc_tokens.items():
        length = lengths[doc_id]
        contributions: list[tuple[str, float]] = []
        score = 0.0
        for term in query_terms:
            frequency = tokens.count(term)
            if frequency == 0:
                continue
            value = idf[term] * (
                frequency * (k1 + 1) / (frequency + k1 * (1 - b + b * length / max(average, 1e-9)))
            )
            score += value
            contributions.append((term, value))
        if score <= 0:
            continue
        ranked_terms = sorted(contributions, key=lambda row: (-row[1], row[0]))
        matched = tuple(term for term, _ in ranked_terms)
        hits.append(Bm25Hit(doc_id=doc_id, score=round(score, 6), matched=matched))

    return sorted(hits, key=lambda hit: (-hit.score, hit.doc_id))
