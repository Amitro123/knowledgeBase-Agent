import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "embeddings: tests that require the embedding model and data/resource_embeddings.json",
    )
    config.addinivalue_line(
        "markers",
        "benchmark: comparative retrieval metrics (graph vs BM25 MRR). They gate "
        "code changes (tests workflow); on a data sync they warn but don't block "
        "publishing",
    )
