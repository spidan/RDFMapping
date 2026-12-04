"""Reads mapping graphs and source graphs.

A mapping graph says which mapping rules to use, a source graph says which
data to map. Both are ordinary named graphs in the store; this module only
finds out what is written in them. It does not run any mapping and does not
download anything: a remote mapping or source is returned as a location (with
its HTTP method and headers) for a later step to fetch.

The names it looks for (prefixes, classes, properties) are in
app/mapping_config.py.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from rdflib import RDF, Graph, Literal, URIRef
from rdflib.term import Node

from app import mapping_config as cfg


class MappingGraphError(ValueError):
    """A mapping or source graph is incomplete or cannot be understood."""


@dataclass
class Mapping:
    node: str                                # IRI of the mapping resource in the graph
    kind: str                                # "inline" or "remote"
    rules: Optional[str] = None              # inline: the mapping rules (YARRRML text)
    location: Optional[str] = None           # remote: where to get the rules
    method: Optional[str] = None             # remote: GET or POST
    headers: Dict[str, str] = field(default_factory=dict)  # remote: headers to send
    data_type: Optional[str] = None          # "xml" or "json" if the graph says so


@dataclass
class Source:
    node: str
    kind: str                                # "inline" or "remote"
    content: Optional[str] = None            # inline: the data as text
    data_type: Optional[str] = None          # "xml" or "json"
    location: Optional[str] = None           # remote: where to get the data
    method: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)


def graph_kind(iri: str) -> str:
    """"mapping", "source" or "other", decided by the start of the graph IRI."""
    for prefix, kind in ((cfg.MAPPING_GRAPH_PREFIX, "mapping"), (cfg.SOURCE_GRAPH_PREFIX, "source")):
        if iri.startswith(prefix) and len(iri) > len(prefix):
            return kind
    return "other"


# ------------------------------------------------- writing (used by the web page)

def make_mapping_graph(iri: str, rules: str) -> Graph:
    """A mapping graph with one inline mapping, checked by reading it back."""
    g = Graph()
    node = URIRef(iri)
    g.add((node, RDF.type, cfg.INLINE_MAPPING))
    g.add((node, cfg.MAPPING_RULES, Literal(rules)))
    read_mappings(g)
    return g


def make_source_graph(iri: str, text: str) -> Graph:
    """A source graph with one inline source, checked by reading it back."""
    kind = _sniff(text)
    if kind is None:
        raise MappingGraphError("Cannot tell whether the data is XML or JSON")
    g = Graph()
    node = URIRef(iri)
    g.add((node, RDF.type, cfg.INLINE_SOURCE))
    g.add((node, cfg.CONTENT, Literal(text)))
    g.add((node, cfg.DATA_TYPE, cfg.XML_DATA_TYPE if kind == "xml" else cfg.JSON_DATA_TYPE))
    read_sources(g)
    return g


# ---------------------------------------------------------------- helpers

def _one(g: Graph, node: Node, prop: URIRef, what: str) -> Optional[Node]:
    values = sorted(set(g.objects(node, prop)), key=str)
    if len(values) > 1:
        raise MappingGraphError(f"{what}: more than one value for <{prop}>")
    return values[0] if values else None


def _text(g: Graph, node: Node, prop: URIRef, what: str) -> str:
    value = _one(g, node, prop, what)
    if value is None or not str(value).strip():
        raise MappingGraphError(f"{what}: <{prop}> is missing or empty")
    return str(value)


def _types(g: Graph, node: Node) -> set:
    return set(g.objects(node, RDF.type))


def _data_type(value: Optional[Node], what: str) -> Optional[str]:
    """ex:dataType may be the XML/JSON data type resource or a plain 'xml' / 'json'."""
    if value is None:
        return None
    if value == cfg.XML_DATA_TYPE or str(value).strip().lower() == "xml":
        return "xml"
    if value == cfg.JSON_DATA_TYPE or str(value).strip().lower() == "json":
        return "json"
    raise MappingGraphError(f"{what}: unknown data type {value}")


def _remote(g: Graph, node: Node, what: str):
    """Location plus the HTTP method and headers described on the location node."""
    loc = _one(g, node, cfg.LOCATION, what)
    if loc is None or not str(loc).strip():
        raise MappingGraphError(f"{what}: <{cfg.LOCATION}> is missing")
    method, headers = "GET", {}
    if isinstance(loc, URIRef):  # headers and method hang on the location resource
        m = _one(g, loc, cfg.METHOD, what)
        if m is not None:
            method = str(m).strip().upper()
            if method not in ("GET", "POST"):
                raise MappingGraphError(f"{what}: method must be GET or POST, not {method!r}")
        for h in g.objects(loc, cfg.HEADER):
            key = _text(g, h, cfg.HEADER_KEY, what + " (header)")
            headers[key] = _text(g, h, cfg.HEADER_VALUE, what + " (header)")
    return str(loc), method, headers


# ---------------------------------------------------------------- mappings

def read_mappings(g: Graph) -> List[Mapping]:
    """All mappings in a mapping graph, in a fixed order (sorted by IRI)."""
    nodes = set(g.subjects(RDF.type, cfg.INLINE_MAPPING)) | set(g.subjects(RDF.type, cfg.REMOTE_MAPPING))
    result = []
    for node in sorted(nodes, key=str):
        what = f"mapping <{node}>"
        types = _types(g, node)
        if cfg.INLINE_MAPPING in types and cfg.REMOTE_MAPPING in types:
            raise MappingGraphError(f"{what} is both inline and remote")
        data_type = _data_type(_one(g, node, cfg.DATA_TYPE, what), what)
        if cfg.INLINE_MAPPING in types:
            result.append(Mapping(str(node), "inline", rules=_text(g, node, cfg.MAPPING_RULES, what),
                                  data_type=data_type))
        else:
            loc, method, headers = _remote(g, node, what)
            result.append(Mapping(str(node), "remote", location=loc, method=method,
                                  headers=headers, data_type=data_type))
    if not result:
        raise MappingGraphError("The mapping graph contains no mapping "
                                f"(expected a <{cfg.INLINE_MAPPING}> or <{cfg.REMOTE_MAPPING}>)")
    return result


# ----------------------------------------------------------------- sources

def _sniff(text: str) -> Optional[str]:
    first = text.lstrip()[:1]
    if first in ("{", "["):
        return "json"
    if first == "<":
        return "xml"
    return None


def read_sources(g: Graph) -> List[Source]:
    """All sources in a source graph, in a fixed order (sorted by IRI)."""
    nodes = set(g.subjects(RDF.type, cfg.INLINE_SOURCE)) | set(g.subjects(RDF.type, cfg.REMOTE_SOURCE))
    result = []
    for node in sorted(nodes, key=str):
        what = f"source <{node}>"
        types = _types(g, node)
        if cfg.INLINE_SOURCE in types and cfg.REMOTE_SOURCE in types:
            raise MappingGraphError(f"{what} is both inline and remote")
        data_type = _data_type(_one(g, node, cfg.DATA_TYPE, what), what)
        if cfg.INLINE_SOURCE in types:
            literal = _one(g, node, cfg.CONTENT, what)
            text = _text(g, node, cfg.CONTENT, what)
            if data_type is None and isinstance(literal, Literal):
                if literal.datatype == cfg.XML_LITERAL:
                    data_type = "xml"
                elif literal.datatype == cfg.JSON_LITERAL:
                    data_type = "json"
            if data_type is None:
                data_type = _sniff(text)
            if data_type is None:
                raise MappingGraphError(f"{what}: cannot tell whether the content is XML or JSON; "
                                        f"add <{cfg.DATA_TYPE}>")
            result.append(Source(str(node), "inline", content=text, data_type=data_type))
        else:
            loc, method, headers = _remote(g, node, what)
            result.append(Source(str(node), "remote", data_type=data_type, location=loc,
                                 method=method, headers=headers))
    if not result:
        raise MappingGraphError("The source graph contains no source "
                                f"(expected a <{cfg.INLINE_SOURCE}> or <{cfg.REMOTE_SOURCE}>)")
    return result
