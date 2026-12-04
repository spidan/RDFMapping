"""SPARQL 1.1 Protocol endpoint (query operation) over the stored graphs.

GET  /sparql?query=...[&default-graph-uri=...][&named-graph-uri=...]
POST /sparql   (application/x-www-form-urlencoded with query=...,
                or application/sparql-query with the query as the body)

If named-graph-uri names a mapping graph and a source graph (recognised by their
IRI prefix, see app/mapping_config.py), the data is mapped first and the result
is the default graph the query runs on. See app/build_graph.py.

Plus a few routes to put graphs into the store:
GET /graphs, PUT /graphs?graph=<iri>, DELETE /graphs?graph=<iri>
POST /mapping-graphs  (stores YARRRML + source text as a mapping graph and a source graph)
"""
import re
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from rdflib import Graph
from fastapi.concurrency import run_in_threadpool
from rdflib.plugins.sparql import prepareQuery
from rdflib.plugins.sparql.algebra import traverse

from app import store
from app.build_graph import GraphNotFoundError, build_from_store
from app import mapping_config as cfg
from app.mapping_graphs import MappingGraphError, graph_kind, make_mapping_graph, make_source_graph

router = APIRouter()

# media type -> (rdflib format, content type we answer with); the first entry is the default
TABLE_FORMATS = {
    "application/sparql-results+json": ("json", "application/sparql-results+json"),
    "application/sparql-results+xml": ("xml", "application/sparql-results+xml"),
    "text/csv": ("csv", "text/csv"),
    "text/tab-separated-values": ("tsv", "text/tab-separated-values"),
    "application/json": ("json", "application/sparql-results+json"),
}
ASK_FORMATS = {k: v for k, v in TABLE_FORMATS.items() if v[0] in ("json", "xml")}
GRAPH_FORMATS = {
    "text/turtle": ("turtle", "text/turtle"),
    "application/rdf+xml": ("xml", "application/rdf+xml"),
    "application/n-triples": ("nt", "application/n-triples"),
    "application/ld+json": ("json-ld", "application/ld+json"),
}
UPLOAD_FORMATS = {"text/turtle": "turtle", "application/n-triples": "nt",
                  "application/rdf+xml": "xml"}


def negotiate(accept: Optional[str], available: dict):
    """Pick a format from the Accept header; no header or */* gives the default."""
    default = next(iter(available))
    if not accept or not accept.strip():
        return available[default]
    wanted = []
    for part in accept.split(","):
        bits = [b.strip() for b in part.split(";")]
        q = 1.0
        for b in bits[1:]:
            if b.startswith("q="):
                try:
                    q = float(b[2:])
                except ValueError:
                    q = 0.0
        if bits[0] and q > 0:
            wanted.append((q, bits[0].lower()))
    for _, media in sorted(wanted, key=lambda w: -w[0]):
        if media in available:
            return available[media]
        if media == "*/*":
            return available[default]
        if media.endswith("/*"):
            for k, v in available.items():
                if k.startswith(media[:-1]):
                    return v
    return None


def to_tsv(res) -> bytes:
    """SPARQL TSV results (rdflib has no TSV writer): ?var header, terms in Turtle syntax."""
    lines = ["\t".join("?" + str(v) for v in res.vars)]
    for row in res:
        lines.append("\t".join("" if t is None else t.n3() for t in row))
    return ("\n".join(lines) + "\n").encode("utf-8")


def run_query(query: str, default_graphs: list, named_graphs: list,
              accept: Optional[str]) -> Response:
    if not query or not query.strip():
        raise HTTPException(status_code=400, detail="No SPARQL query given (parameter 'query')")
    try:
        pq = prepareQuery(query)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Malformed SPARQL query: {e}")

    services = []
    traverse(pq.algebra, visitPost=lambda n: services.append(1)
             if getattr(n, "name", None) == "ServiceGraphPattern" else None)
    if services:
        raise HTTPException(status_code=400, detail="SERVICE clauses are not allowed")

    # Named graphs of the request that are mapping or source graphs. Only the request
    # counts here, not FROM NAMED in the query text.
    mapping_iris = [i for i in named_graphs if graph_kind(i) == "mapping"]
    source_iris = [i for i in named_graphs if graph_kind(i) == "source"]
    mapping_mode = bool(mapping_iris or source_iris)

    # FROM / FROM NAMED in the query. rdflib would download those IRIs from the
    # web, so take them out and resolve them against the stored graphs only.
    # A dataset given as request parameters wins over the query's own (protocol).
    clauses = pq.algebra.pop("datasetClause", None) or []
    if not default_graphs and not named_graphs:
        default_graphs = [str(c["default"]) for c in clauses if "default" in c]
        named_graphs = [str(c["named"]) for c in clauses if "named" in c]

    kind = pq.algebra.name  # SelectQuery, AskQuery, ConstructQuery, DescribeQuery
    if kind == "SelectQuery":
        available = TABLE_FORMATS
    elif kind == "AskQuery":
        available = ASK_FORMATS
    else:
        available = GRAPH_FORMATS
    chosen = negotiate(accept, available)
    if chosen is None:
        raise HTTPException(status_code=406,
                            detail="Supported result formats: " + ", ".join(available))
    fmt, content_type = chosen

    data = None
    if mapping_mode:
        # Map first.
        # Every other graph of the request is merged into the default graph together with the result.
        merge = default_graphs + [i for i in named_graphs if graph_kind(i) == "other"]
        try:
            data = build_from_store(mapping_iris, source_iris)
        except GraphNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except MappingGraphError as e:
            raise HTTPException(status_code=400, detail=str(e))

    try:
        with store.lock:
            target = store.view_with(data, merge) if mapping_mode else store.view(default_graphs, named_graphs)
            res = target.query(pq)
            body = to_tsv(res) if fmt == "tsv" else res.serialize(format=fmt)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query failed: {e}")
    return Response(content=body, media_type=content_type)


@router.get("/sparql")
async def sparql_get(request: Request, query: Optional[str] = Query(None, description="The SPARQL query")):
    params = request.query_params
    queries = params.getlist("query")
    if len(queries) > 1:
        raise HTTPException(status_code=400, detail="Only one 'query' parameter is allowed")
    return await run_in_threadpool(
        run_query, queries[0] if queries else "",
        params.getlist("default-graph-uri"), params.getlist("named-graph-uri"),
        request.headers.get("accept"))


@router.post("/sparql")
async def sparql_post(request: Request):
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    graphs = request.query_params.getlist("default-graph-uri")
    named = request.query_params.getlist("named-graph-uri")
    if ctype == "application/sparql-query":
        try:
            query = (await request.body()).decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="The query must be UTF-8 text")
    elif ctype == "application/x-www-form-urlencoded":
        form = await request.form()
        if "update" in form:
            raise HTTPException(status_code=400, detail="SPARQL updates are not supported")
        queries = form.getlist("query")
        if len(queries) > 1:
            raise HTTPException(status_code=400, detail="Only one 'query' parameter is allowed")
        query = queries[0] if queries else ""
        graphs += form.getlist("default-graph-uri")
        named += form.getlist("named-graph-uri")
    else:
        raise HTTPException(status_code=415,
                            detail="Use application/x-www-form-urlencoded or application/sparql-query")
    return await run_in_threadpool(run_query, query, graphs, named, request.headers.get("accept"))


# ---- putting graphs into the store ----

@router.get("/graphs")
async def graphs_list():
    return await run_in_threadpool(store.list_graphs)


@router.put("/graphs")
async def graphs_put(request: Request, graph: str = Query(...)):
    ctype = request.headers.get("content-type", "text/turtle").split(";")[0].strip().lower()
    fmt = UPLOAD_FORMATS.get(ctype, "turtle")
    try:
        data = (await request.body()).decode("utf-8")
        n = await run_in_threadpool(store.put_graph, graph, data, fmt)
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="The data must be UTF-8 text")
    except store.StoreError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"graph": graph, "triples": n}


class MappingGraphsIn(BaseModel):
    name: str
    mapping: str      # YARRRML text
    source: str       # XML or JSON text
    overwrite: bool = False


NAME_RE = re.compile(r"^[A-Za-z0-9._~-]+$")


def _store_mapping_graphs(body: MappingGraphsIn):
    name = body.name.strip()
    if not NAME_RE.match(name):
        raise HTTPException(status_code=400,
                            detail="The name may only contain letters, digits and . _ ~ -")
    m_iri, s_iri = cfg.MAPPING_GRAPH_PREFIX + name, cfg.SOURCE_GRAPH_PREFIX + name
    try:
        mg, sg = make_mapping_graph(m_iri, body.mapping), make_source_graph(s_iri, body.source)
    except MappingGraphError as e:
        raise HTTPException(status_code=400, detail=str(e))
    existing = [i for i in (m_iri, s_iri) if store.get_graph(i) is not None]
    if existing and not body.overwrite:
        return JSONResponse(status_code=409, content={"detail": "Graph already exists", "exists": existing})
    try:
        for iri, g in ((m_iri, mg), (s_iri, sg)):
            store.put_graph(iri, g.serialize(format="turtle"))
    except store.StoreError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"mapping_graph": m_iri, "source_graph": s_iri, "replaced": existing}


@router.post("/mapping-graphs")
async def mapping_graphs_post(body: MappingGraphsIn):
    return await run_in_threadpool(_store_mapping_graphs, body)


@router.delete("/graphs")
async def graphs_delete(graph: str = Query(...)):
    try:
        found = await run_in_threadpool(store.delete_graph, graph)
    except store.StoreError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not found:
        raise HTTPException(status_code=404, detail="No such graph")
    return Response(status_code=204)
