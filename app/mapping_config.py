"""Names used by the mapping-graph feature, all in one place.
"""
import os

from rdflib import RDF, Namespace

# ---- graph IRIs: the prefix tells what kind of graph a named graph is ----

def _prefix(env_name: str, default: str) -> str:
    value = os.environ.get(env_name, default)
    return value if value.endswith("/") else value + "/"


# <prefix><mappingId>  : a mapping graph (which mapping to use)
MAPPING_GRAPH_PREFIX = _prefix("MAPPING_GRAPH_PREFIX", "http://thetrustproject.eu/wp24/mapping/")
# <prefix><sourceId>   : a source graph (which data to map)
SOURCE_GRAPH_PREFIX = _prefix("SOURCE_GRAPH_PREFIX", "http://thetrustproject.eu/wp24/source/")

# ---- vocabulary ----

# map: the mapping vocabulary
MAP = Namespace(os.environ.get("MAP_NAMESPACE", "http://www.example.org/trustproject/mapping#"))
EX = Namespace(os.environ.get("EX_NAMESPACE", "http://example.org#"))

# classes: a mapping or a source is given remotely (a location) or inline (the text itself)
REMOTE_MAPPING = MAP.RemoteMapping
INLINE_MAPPING = MAP.InlineMapping
REMOTE_SOURCE = MAP.RemoteSource
INLINE_SOURCE = MAP.InlineSource

# properties
MAPPING_RULES = MAP.mappingRules   # inline mapping: the rules as a text string
CONTENT = EX.content               # inline source: the data (XML literal, JSON or text)
LOCATION = EX.location             # remote mapping/source: where to get it
DATA_TYPE = EX.dataType            # remote source (and mapping): XML or JSON
HEADER = EX.header                 # remote: an HTTP header to send ...
HEADER_KEY = EX.key                # ... its name
HEADER_VALUE = EX.value            # ... and its value
METHOD = EX.method                 # remote: HTTP method, GET or POST

# data types of a source.
XML_DATA_TYPE = EX.XMLDataType
JSON_DATA_TYPE = EX.JSONDataType
# inline sources can also say it with the literal's own datatype
XML_LITERAL = RDF.XMLLiteral
JSON_LITERAL = RDF.JSON
