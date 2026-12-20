import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "hybrid: tests that require the embedding model (concept or resource embeddings)",
    )
