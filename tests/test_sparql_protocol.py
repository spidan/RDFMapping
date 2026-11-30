"""Tests for the SPARQL 1.1 Protocol query operation.

The test names follow the W3C protocol test suite
(https://w3c.github.io/rdf-tests/sparql/sparql11/protocol/). The suite only
describes each test; the code here is written from those descriptions.
Update tests are left out on purpose: this endpoint is read-only.
"""
import urllib.parse

import pytest

from tests.conftest import G1, G2, SELECT_WORKS, subjects

JSON = "application/sparql-results+json"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
DIRECT = {"Content-Type": "application/sparql-query"}

A1, A2, B1 = "http://example.org/a1", "http://example.org/a2", "http://example.org/b1"


# ---------------------------------------------------------------- query_*

def test_query_get(loaded):
    r = loaded.get("/sparql", params={"query": SELECT_WORKS})
    assert r.status_code == 200
    assert subjects(r) == [A1, A2, B1]


def test_query_post_form(loaded):
    r = loaded.post("/sparql", data={"query": SELECT_WORKS})
    assert r.status_code == 200
    assert subjects(r) == [A1, A2, B1]


def test_query_post_direct(loaded):
    r = loaded.post("/sparql", content=SELECT_WORKS, headers=DIRECT)
    assert r.status_code == 200
    assert subjects(r) == [A1, A2, B1]


def test_get_and_post_give_the_same_result(loaded):
    get = loaded.get("/sparql", params={"query": SELECT_WORKS}).json()
    form = loaded.post("/sparql", data={"query": SELECT_WORKS}).json()
    direct = loaded.post("/sparql", content=SELECT_WORKS, headers=DIRECT).json()
    assert get == form == direct


def test_query_is_decoded_as_utf8(loaded):
    q = 'SELECT ?s WHERE { ?s ?p ?o FILTER(?o = "Übergangsvorschrift – €") }'
    assert loaded.get("/sparql", params={"query": q}).status_code == 200
    assert loaded.post("/sparql", content=q.encode("utf-8"), headers=DIRECT).status_code == 200


# ------------------------------------------------- query_content_type_*

SELECT_TYPES = {JSON, "application/sparql-results+xml", "text/csv", "text/tab-separated-values"}
ASK_TYPES = {JSON, "application/sparql-results+xml"}
GRAPH_TYPES = {"application/rdf+xml", "text/turtle", "application/n-triples"}


def ctype(response):
    return response.headers["content-type"].split(";")[0].strip()


@pytest.mark.parametrize("accept", [None, JSON, "application/sparql-results+xml",
                                    "text/csv", "text/tab-separated-values", "*/*"])
def test_query_content_type_select(loaded, accept):
    headers = {"Accept": accept} if accept else {}
    r = loaded.get("/sparql", params={"query": SELECT_WORKS}, headers=headers)
    assert r.status_code == 200
    assert ctype(r) in SELECT_TYPES
    if accept and accept != "*/*":
        assert ctype(r) == accept


@pytest.mark.parametrize("accept", [None, JSON, "application/sparql-results+xml"])
def test_query_content_type_ask(loaded, accept):
    headers = {"Accept": accept} if accept else {}
    r = loaded.get("/sparql", params={"query": "ASK { ?s ?p ?o }"}, headers=headers)
    assert r.status_code == 200
    assert ctype(r) in ASK_TYPES
    if ctype(r) == JSON:
        assert r.json()["boolean"] is True


@pytest.mark.parametrize("accept", [None, "text/turtle", "application/rdf+xml",
                                    "application/n-triples"])
@pytest.mark.parametrize("query", ["CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
                                   "DESCRIBE <http://example.org/a1>"])
def test_query_content_type_construct_and_describe(loaded, query, accept):
    headers = {"Accept": accept} if accept else {}
    r = loaded.get("/sparql", params={"query": query}, headers=headers)
    assert r.status_code == 200
    assert ctype(r) in GRAPH_TYPES
    if accept:
        assert ctype(r) == accept


def test_accept_with_q_values_and_fallback(loaded):
    r = loaded.get("/sparql", params={"query": SELECT_WORKS},
                   headers={"Accept": "text/csv;q=0.5, application/sparql-results+xml;q=0.9"})
    assert ctype(r) == "application/sparql-results+xml"
    r = loaded.get("/sparql", params={"query": SELECT_WORKS},
                   headers={"Accept": "text/html, */*;q=0.1"})
    assert r.status_code == 200 and ctype(r) in SELECT_TYPES


def test_unsupported_accept_is_406(loaded):
    r = loaded.get("/sparql", params={"query": SELECT_WORKS}, headers={"Accept": "image/png"})
    assert r.status_code == 406


# ------------------------------------------------ query_dataset_*

def test_query_dataset_default_graphs_get(loaded):
    r = loaded.get("/sparql", params={"query": SELECT_WORKS, "default-graph-uri": G2})
    assert subjects(r) == [B1]
    r = loaded.get("/sparql", params=[("query", SELECT_WORKS),
                                      ("default-graph-uri", G1), ("default-graph-uri", G2)])
    assert subjects(r) == [A1, A2, B1]


def test_query_dataset_default_graphs_post(loaded):
    r = loaded.post("/sparql", data={"query": SELECT_WORKS, "default-graph-uri": G2})
    assert subjects(r) == [B1]
    r = loaded.post("/sparql", params={"default-graph-uri": G1}, content=SELECT_WORKS,
                    headers=DIRECT)
    assert subjects(r) == [A1, A2]


GRAPH_QUERY = "SELECT ?s WHERE { GRAPH ?g { ?s a <http://publications.europa.eu/ontology/cdm#work> } }"


def test_query_dataset_named_graphs_get(loaded):
    r = loaded.get("/sparql", params={"query": GRAPH_QUERY, "named-graph-uri": G2})
    assert subjects(r) == [B1]
    # with a named graph given, the default graph is empty
    r = loaded.get("/sparql", params={"query": SELECT_WORKS, "named-graph-uri": G2})
    assert subjects(r) == []


def test_query_dataset_named_graphs_post(loaded):
    r = loaded.post("/sparql", data={"query": GRAPH_QUERY, "named-graph-uri": G1})
    assert subjects(r) == [A1, A2]
    r = loaded.post("/sparql", params={"named-graph-uri": G2}, content=GRAPH_QUERY, headers=DIRECT)
    assert subjects(r) == [B1]


def test_query_dataset_full(loaded):
    """Default and named graphs in one request."""
    q = ("SELECT ?s ?g WHERE { { ?s a <http://publications.europa.eu/ontology/cdm#work> "
         "BIND('default' AS ?g) } UNION { GRAPH ?n { ?s a <http://publications.europa.eu/ontology/cdm#work> } "
         "BIND(STR(?n) AS ?g) } }")
    r = loaded.get("/sparql", params={"query": q, "default-graph-uri": G1, "named-graph-uri": G2})
    rows = {(b["s"]["value"], b["g"]["value"]) for b in r.json()["results"]["bindings"]}
    assert rows == {(A1, "default"), (A2, "default"), (B1, G2)}


def test_query_multiple_dataset(loaded):
    """FROM in the query and a dataset in the request: the request wins."""
    q = "SELECT ?s FROM <%s> WHERE { ?s a <http://publications.europa.eu/ontology/cdm#work> }" % G2
    r = loaded.get("/sparql", params={"query": q, "default-graph-uri": G1})
    assert subjects(r) == [A1, A2]


def test_from_clause_without_request_dataset(loaded):
    q = "SELECT ?s FROM <%s> WHERE { ?s a <http://publications.europa.eu/ontology/cdm#work> }" % G2
    assert subjects(loaded.get("/sparql", params={"query": q})) == [B1]


def test_from_clause_never_downloads_anything(loaded):
    """An unknown FROM IRI is an empty graph; the service must not fetch it."""
    q = "SELECT ?s FROM <http://127.0.0.1:9/x.ttl> WHERE { ?s ?p ?o }"
    r = loaded.get("/sparql", params={"query": q})
    assert r.status_code == 200 and subjects(r) == []


def test_unknown_graph_gives_empty_result(loaded):
    r = loaded.get("/sparql", params={"query": SELECT_WORKS,
                                      "default-graph-uri": "http://example.org/none"})
    assert r.status_code == 200 and subjects(r) == []


def test_graph_variable_lists_graphs(loaded):
    q = "SELECT ?s WHERE { GRAPH ?g { ?s ?p ?o } }"  # ?s is only to keep subjects() usable
    q = "SELECT DISTINCT (?g AS ?s) WHERE { GRAPH ?g { ?x ?p ?o } }"
    assert subjects(loaded.get("/sparql", params={"query": q})) == sorted([G1, G2])


# ------------------------------------------------------------- bad_*

@pytest.mark.parametrize("method", ["put", "delete", "patch"])
def test_bad_query_method(loaded, method):
    r = getattr(loaded, method)("/sparql", params={"query": SELECT_WORKS})
    assert r.status_code == 405


def test_bad_multiple_queries(loaded):
    r = loaded.get("/sparql", params=[("query", SELECT_WORKS), ("query", "ASK { ?s ?p ?o }")])
    assert r.status_code == 400
    body = urllib.parse.urlencode([("query", SELECT_WORKS), ("query", "ASK { ?s ?p ?o }")])
    assert loaded.post("/sparql", content=body, headers=FORM).status_code == 400
    assert loaded.post("/sparql", content=SELECT_WORKS + " " + SELECT_WORKS,
                       headers=DIRECT).status_code == 400


def test_bad_query_wrong_media_type(loaded):
    r = loaded.post("/sparql", content=SELECT_WORKS, headers={"Content-Type": "text/plain"})
    assert r.status_code == 415


def test_bad_query_missing_form_type(loaded):
    body = urllib.parse.urlencode({"query": SELECT_WORKS})
    r = loaded.post("/sparql", content=body.encode())  # no Content-Type at all
    assert r.status_code == 415


def test_bad_query_missing_direct_type(loaded):
    r = loaded.post("/sparql", content=SELECT_WORKS.encode())  # no Content-Type at all
    assert r.status_code == 415


def test_bad_query_non_utf8(loaded):
    r = loaded.post("/sparql", content=SELECT_WORKS.encode("utf-16"), headers=DIRECT)
    assert r.status_code == 400


def test_bad_query_syntax(loaded):
    assert loaded.get("/sparql", params={"query": "SELEKT nonsense"}).status_code == 400
    assert loaded.post("/sparql", content="SELECT {", headers=DIRECT).status_code == 400


def test_missing_query_is_400(loaded):
    assert loaded.get("/sparql").status_code == 400
    assert loaded.post("/sparql", content="foo=bar", headers=FORM).status_code == 400
    assert loaded.post("/sparql", content="", headers=DIRECT).status_code == 400


# -------------------------------------------------- read-only guarantees

@pytest.mark.parametrize("update", ["DROP ALL", "INSERT DATA { <http://x/a> <http://x/p> 1 }",
                                    "DELETE WHERE { ?s ?p ?o }"])
def test_updates_are_refused_and_change_nothing(loaded, update):
    assert loaded.post("/sparql", data={"update": update}).status_code == 400
    assert loaded.post("/sparql", content=update,
                       headers={"Content-Type": "application/sparql-update"}).status_code == 415
    assert loaded.get("/sparql", params={"query": update}).status_code == 400
    assert subjects(loaded.get("/sparql", params={"query": SELECT_WORKS})) == [A1, A2, B1]


def test_service_clause_is_refused(loaded):
    q = "SELECT * WHERE { SERVICE <http://127.0.0.1:9/sparql> { ?s ?p ?o } }"
    assert loaded.get("/sparql", params={"query": q}).status_code == 400


def test_the_word_service_in_a_literal_is_fine(loaded):
    q = 'SELECT ?s WHERE { ?s ?p ?o FILTER(CONTAINS(?o, "service")) }'
    r = loaded.get("/sparql", params={"query": q})
    assert r.status_code == 200 and subjects(r) == [A1]


def test_tsv_result_shape(loaded):
    q = 'SELECT ?s ?o WHERE { ?s <http://example.org/text> ?o FILTER(?o = "Second") }'
    r = loaded.get("/sparql", params={"query": q}, headers={"Accept": "text/tab-separated-values"})
    assert r.text == '?s\t?o\n<http://example.org/a2>\t"Second"\n'
