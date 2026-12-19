import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "hybrid: tests that require concept embeddings and the embedding model",
    )
