import math

from aegisloop.infrastructure.models.embeddings import HashEmbeddingProvider


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def test_hash_embedding_is_deterministic_and_normalised() -> None:
    provider = HashEmbeddingProvider(dim=64)
    first = provider.embed("先给结论，再列证据")
    second = provider.embed("先给结论，再列证据")
    assert first == second
    assert len(first) == 64
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-6)


def test_hash_embedding_matches_shared_words_better_than_unrelated_text() -> None:
    provider = HashEmbeddingProvider(dim=64)
    query = provider.embed("用户偏好先给结论")
    related = provider.embed("用户偏好：先给结论，再列证据")
    unrelated = provider.embed("今天的天气是多云转晴")
    assert _cosine(query, related) > _cosine(query, unrelated)
