"""Builds a data graph from mapping graphs and source graphs.

Reads the mapping rules and the source data out of the named graphs (see
mapping_graphs.py), runs the existing mapping (run_mapping, YARRRML to RML to
RDF) for every mapping on every source, and merges the results into one graph.

Only inline mappings and sources are supported so far. A remote one gives a
MappingGraphError saying so. A mapping is only applied to sources of the data
type it reads (a ~jsonpath mapping reads JSON, any other reads XML).
"""
from typing import List

from fastapi import HTTPException
from rdflib import Graph

from app import store
from app.mapping_graphs import (Mapping, MappingGraphError, Source, graph_kind,
                                read_mappings, read_sources)
from app.query_api import detect_format, run_mapping


class GraphNotFoundError(MappingGraphError):
    """A named mapping or source graph is not in the store."""


class IncompatibleError(MappingGraphError):
    """A mapping cannot be applied to a source (different data types)."""


def load_graph(iri: str, expected: str) -> Graph:
    """A stored mapping or source graph; expected is "mapping" or "source"."""
    if graph_kind(iri) != expected:
        raise MappingGraphError(f"<{iri}> is not a {expected} graph (wrong IRI prefix)")
    g = store.get_graph(iri)
    if g is None:
        raise GraphNotFoundError(f"The {expected} graph <{iri}> is not stored")
    return g


def _wanted_type(mapping: Mapping) -> str:
    """The data type a mapping reads. The rules decide: ~jsonpath means JSON, otherwise XML."""
    wanted = detect_format(mapping.rules)
    if mapping.data_type and mapping.data_type != wanted:
        raise IncompatibleError(f"Incompatible mapping: <{mapping.node}> says it reads "
                                f"{mapping.data_type}, but its rules read {wanted}")
    return wanted


def build_data_graph(mappings: List[Mapping], sources: List[Source], clean_xml: bool = False) -> Graph:
    """Map the sources with the mappings and merge everything into one graph.

    A mapping is applied to every source of the data type it reads (XML or JSON).
    A mapping without such a source, or a source no mapping can read, is an error.
    """
    if not mappings or not sources:
        raise MappingGraphError("A mapping and a source are both needed")
    for item in [*mappings, *sources]:
        if item.kind != "inline":
            raise MappingGraphError(f"<{item.node}> is given remotely; "
                                    "remote locations are not supported yet")

    pairs = []
    for m in mappings:
        wanted = _wanted_type(m)
        matching = [s for s in sources if s.data_type == wanted]
        if not matching:
            raise IncompatibleError(f"Incompatible mapping: <{m.node}> reads {wanted}, "
                                    "but none of the sources is " + wanted)
        pairs += [(m, s) for s in matching]
    for s in sources:
        if not any(s is p[1] for p in pairs):
            raise IncompatibleError(f"Incompatible source: no mapping reads {s.data_type} "
                                    f"(source <{s.node}>)")

    result = Graph()
    for m, s in pairs:
        try:
            ttl = run_mapping(m.rules, s.content.encode("utf-8"), clean_xml=clean_xml)
        except HTTPException as e:
            raise HTTPException(
                status_code=e.status_code,
                detail=f"Mapping <{m.node}> could not be applied to source <{s.node}>: {e.detail}")
        try:
            result.parse(data=ttl, format="turtle")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Could not parse the mapping output: {e}")
    return result


def build_from_store(mapping_iris: List[str], source_iris: List[str], clean_xml: bool = False) -> Graph:
    """Read the named graphs from the store and build the data graph from them."""
    if not mapping_iris or not source_iris:
        raise MappingGraphError("Name at least one mapping graph and one source graph")
    mappings = [m for iri in mapping_iris for m in read_mappings(load_graph(iri, "mapping"))]
    sources = [s for iri in source_iris for s in read_sources(load_graph(iri, "source"))]
    return build_data_graph(mappings, sources, clean_xml=clean_xml)
