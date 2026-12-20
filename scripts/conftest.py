import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "embeddings: tests that require the embedding model and data/resource_embeddings.json",
    )
