"""Tests for the graph store routes (PUT/GET/DELETE /graphs) and persistence."""
from app import store
from tests.conftest import G1, G2, SELECT_WORKS, TTL1, TTL2, subjects

TURTLE = {"Content-Type": "text/turtle"}


def test_put_stores_and_lists(client):
    r = client.put("/graphs", params={"graph": G1}, content=TTL1, headers=TURTLE)
    assert r.status_code == 200 and r.json() == {"graph": G1, "triples": 4}
    assert client.get("/graphs").json() == [{"graph": G1, "triples": 4}]


def test_put_replaces_the_graph(loaded):
    loaded.put("/graphs", params={"graph": G1},
               content="@prefix ex: <http://example.org/> . ex:only a ex:One .", headers=TURTLE)
    assert subjects(loaded.get("/sparql", params={"query": SELECT_WORKS})) == ["http://example.org/b1"]


def test_bad_iri_and_bad_turtle_are_400_and_keep_old_data(loaded):
    assert loaded.put("/graphs", params={"graph": "not an iri"}, content=TTL1,
                      headers=TURTLE).status_code == 400
    assert loaded.put("/graphs", params={"graph": G1}, content="this is not turtle",
                      headers=TURTLE).status_code == 400
    assert len(subjects(loaded.get("/sparql", params={"query": SELECT_WORKS}))) == 3


def test_delete(loaded):
    assert loaded.delete("/graphs", params={"graph": G2}).status_code == 204
    assert loaded.delete("/graphs", params={"graph": G2}).status_code == 404
    assert [g["graph"] for g in loaded.get("/graphs").json()] == [G1]


def test_graphs_survive_a_restart(loaded):
    """Forget everything in memory, reload from the saved files."""
    from rdflib import Dataset
    store.dataset.__init__(default_union=True)
    assert loaded.get("/graphs").json() == []
    assert store.load_all() == 2
    assert sorted(g["graph"] for g in loaded.get("/graphs").json()) == sorted([G1, G2])
    assert len(subjects(loaded.get("/sparql", params={"query": SELECT_WORKS}))) == 3
