import os
import tempfile

# Must be set before the app is imported: the store reads it at import time.
os.environ["GRAPH_DIR"] = tempfile.mkdtemp(prefix="rdf-test-graphs-")

import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app

G1 = "http://publications.europa.eu/resource/celex/32016R0679"
G2 = "http://publications.europa.eu/resource/celex/32026R1744"

TTL1 = """@prefix cdm: <http://publications.europa.eu/ontology/cdm#> .
@prefix ex: <http://example.org/> .
ex:a1 a cdm:work ; ex:text "The service shall apply" .
ex:a2 a cdm:work ; ex:text "Second" .
"""
TTL2 = """@prefix cdm: <http://publications.europa.eu/ontology/cdm#> .
@prefix ex: <http://example.org/> .
ex:b1 a cdm:work ; ex:text "From the other act" .
"""

# ?s for every cdm:work in the dataset's default graph
SELECT_WORKS = ("SELECT ?s WHERE { ?s a <http://publications.europa.eu/ontology/cdm#work> } "
                "ORDER BY ?s")


@pytest.fixture
def client():
    """A client with an empty store; the store is emptied again afterwards."""
    with TestClient(app) as c:
        _empty_store()
        yield c
        _empty_store()


@pytest.fixture
def loaded(client):
    """The same client with two stored graphs: G1 (2 works) and G2 (1 work)."""
    assert client.put("/graphs", params={"graph": G1}, content=TTL1,
                      headers={"Content-Type": "text/turtle"}).status_code == 200
    assert client.put("/graphs", params={"graph": G2}, content=TTL2,
                      headers={"Content-Type": "text/turtle"}).status_code == 200
    return client


def _empty_store():
    for item in store.list_graphs():
        store.delete_graph(item["graph"])


def subjects(response):
    """The ?s values of a SELECT result in SPARQL JSON, as a sorted list."""
    return sorted(b["s"]["value"] for b in response.json()["results"]["bindings"])
