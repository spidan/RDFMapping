"""Tests for reading mapping graphs and source graphs (app/mapping_graphs.py)."""
import pytest
from rdflib import RDF, Graph, Literal, URIRef

from app import mapping_config as cfg
from app import store
from app.mapping_graphs import (MappingGraphError, graph_kind, read_mappings, read_sources)

YARRRML = """prefixes:
  ex: http://example.org/
mappings:
  work:
    sources:
      - ['source.json~jsonpath', '$.items[*]']
    s: ex:$(id)
    po:
      - [a, ex:Work]
      - [ex:title, "Überschrift \\"quoted\\""]
"""


def parse(turtle: str) -> Graph:
    g = Graph()
    g.parse(data=f"@prefix map: <{cfg.MAP}> .\n@prefix ex: <{cfg.EX}> .\n"
                 "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
                 "@prefix xs: <http://www.w3.org/2001/XMLSchema#> .\n" + turtle, format="turtle")
    return g


# ------------------------------------------------------------- graph_kind

def test_graph_kind_by_prefix():
    assert graph_kind(cfg.MAPPING_GRAPH_PREFIX + "mapA") == "mapping"
    assert graph_kind(cfg.SOURCE_GRAPH_PREFIX + "srcA") == "source"
    assert graph_kind("http://publications.europa.eu/resource/celex/32016R0679") == "other"


def test_graph_kind_needs_an_id_after_the_prefix():
    assert graph_kind(cfg.MAPPING_GRAPH_PREFIX) == "other"
    assert graph_kind(cfg.SOURCE_GRAPH_PREFIX) == "other"


# ---------------------------------------------------------------- mappings

def test_inline_mapping():
    g = parse('<http://m/1> a map:InlineMapping ; map:mappingRules "dump mapping rules here"^^xs:string .')
    [m] = read_mappings(g)
    assert (m.node, m.kind, m.rules) == ("http://m/1", "inline", "dump mapping rules here")


def test_inline_mapping_keeps_multiline_yarrrml_exactly():
    g = Graph()
    node = URIRef("http://m/1")
    g.add((node, RDF.type, cfg.INLINE_MAPPING))
    g.add((node, cfg.MAPPING_RULES, Literal(YARRRML)))
    assert read_mappings(g)[0].rules == YARRRML


def test_remote_mapping_with_method_and_headers():
    g = parse("""
<http://m/1> a map:RemoteMapping ; ex:location <http://files/mapping> .
<http://files/mapping> ex:header ex:h1, ex:h2 ; ex:method "post" .
ex:h1 ex:key "Authorization" ; ex:value "Bearer abc" .
ex:h2 ex:key "Accept" ; ex:value "text/yaml" .
""")
    [m] = read_mappings(g)
    assert (m.kind, m.location, m.method) == ("remote", "http://files/mapping", "POST")
    assert m.headers == {"Authorization": "Bearer abc", "Accept": "text/yaml"}


def test_remote_mapping_defaults_to_get():
    g = parse("<http://m/1> a map:RemoteMapping ; ex:location <http://files/mapping> .")
    [m] = read_mappings(g)
    assert m.method == "GET" and m.headers == {}


def test_mapping_data_type():
    g = parse("""<http://m/1> a map:InlineMapping ; map:mappingRules "x" ; ex:dataType ex:XMLDataType .
                 <http://m/2> a map:InlineMapping ; map:mappingRules "y" ; ex:dataType "json" .""")
    assert [m.data_type for m in read_mappings(g)] == ["xml", "json"]


def test_several_mappings_come_in_a_fixed_order():
    g = parse("""<http://m/b> a map:InlineMapping ; map:mappingRules "B" .
                 <http://m/a> a map:InlineMapping ; map:mappingRules "A" .""")
    assert [m.rules for m in read_mappings(g)] == ["A", "B"]


@pytest.mark.parametrize("turtle", [
    "",                                                                      # nothing in the graph
    "<http://m/1> ex:something ex:else .",                                   # no mapping type
    "<http://m/1> a map:InlineMapping .",                                    # no rules
    '<http://m/1> a map:InlineMapping ; map:mappingRules "   " .',           # blank rules
    '<http://m/1> a map:InlineMapping ; map:mappingRules "a", "b" .',        # two rule texts
    "<http://m/1> a map:RemoteMapping .",                                    # no location
    '<http://m/1> a map:InlineMapping, map:RemoteMapping ; map:mappingRules "x" ; ex:location <http://f> .',
    '<http://m/1> a map:InlineMapping ; map:mappingRules "x" ; ex:dataType "csv" .',
    "<http://m/1> a map:RemoteMapping ; ex:location <http://f> . <http://f> ex:method \"DELETE\" .",
    "<http://m/1> a map:RemoteMapping ; ex:location <http://f> . <http://f> ex:header ex:h . ex:h ex:key \"K\" .",
])
def test_bad_mapping_graphs(turtle):
    with pytest.raises(MappingGraphError):
        read_mappings(parse(turtle))


# ----------------------------------------------------------------- sources

def test_inline_xml_source_from_the_example():
    g = parse("""<http://s/1> a map:InlineSource ;
                 ex:content "<mapMe id='mapID'>I want to be mapped</mapMe>"^^rdf:XMLLiteral .""")
    [s] = read_sources(g)
    assert (s.kind, s.data_type) == ("inline", "xml")
    assert s.content == '<mapMe id="mapID">I want to be mapped</mapMe>'  # same XML, quotes normalised


def test_inline_json_source_is_kept_exactly():
    g = parse('<http://s/1> a map:InlineSource ; ex:content """{"a": [1, 2],  "b": "x"}"""^^rdf:JSON .')
    [s] = read_sources(g)
    assert (s.data_type, s.content) == ("json", '{"a": [1, 2],  "b": "x"}')


def test_inline_source_type_from_data_type_property():
    g = parse('<http://s/1> a map:InlineSource ; ex:dataType ex:XMLDataType ; ex:content "<a/>" .')
    assert read_sources(g)[0].data_type == "xml"


def test_inline_source_type_is_guessed_from_the_text():
    g = parse("""<http://s/1> a map:InlineSource ; ex:content "  [1, 2]" .
                 <http://s/2> a map:InlineSource ; ex:content "<a><b/></a>" .""")
    assert [s.data_type for s in read_sources(g)] == ["json", "xml"]


def test_remote_source():
    g = parse("""<http://s/1> a map:RemoteSource ; ex:location <http://files/data> ; ex:dataType ex:XMLDataType .
                 <http://files/data> ex:method "GET" ; ex:header ex:h .
                 ex:h ex:key "Accept-Language" ; ex:value "eng" .""")
    [s] = read_sources(g)
    assert (s.kind, s.location, s.method, s.data_type) == ("remote", "http://files/data", "GET", "xml")
    assert s.headers == {"Accept-Language": "eng"} and s.content is None


@pytest.mark.parametrize("turtle", [
    "",
    "<http://s/1> a map:InlineSource .",                                      # no content
    '<http://s/1> a map:InlineSource ; ex:content "just some words" .',      # type cannot be told
    '<http://s/1> a map:InlineSource ; ex:content "" .',
    "<http://s/1> a map:RemoteSource .",                                      # no location
    '<http://s/1> a map:InlineSource ; ex:content "<a/>" ; ex:dataType "csv" .',
])
def test_bad_source_graphs(turtle):
    with pytest.raises(MappingGraphError):
        read_sources(parse(turtle))


# -------------------------------------------------- through the graph store

def test_graphs_read_the_same_after_storing_and_reloading():
    """Mapping text with newlines, quotes and umlauts must survive the .ttl file."""
    g = Graph()
    node = URIRef("http://m/1")
    g.add((node, RDF.type, cfg.INLINE_MAPPING))
    g.add((node, cfg.MAPPING_RULES, Literal(YARRRML)))
    iri = cfg.MAPPING_GRAPH_PREFIX + "storetest"
    store.put_graph(iri, g.serialize(format="turtle"))
    try:
        store.dataset.__init__(default_union=True)  # forget memory, reload from the files
        store.load_all()
        assert read_mappings(store.dataset.graph(URIRef(iri)))[0].rules == YARRRML
    finally:
        store.delete_graph(iri)
