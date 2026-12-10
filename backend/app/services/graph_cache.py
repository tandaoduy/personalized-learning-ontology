"""Fast loading of the big RDF/XML ontology.

Parsing the ~20 MB RDF/XML takes 8-14 s; unpickling an already parsed rdflib Graph takes ~2 s.
The cache file lives next to the source and is valid only for the exact (size, mtime, rdflib)
of the source, so any ontology change silently falls back to a normal parse and refreshes it.
"""
from __future__ import annotations

import logging
import os
import pickle
from pathlib import Path

import rdflib
from rdflib import Graph

log = logging.getLogger(__name__)
_FORMAT = 1


def _key(path: Path) -> tuple:
    st = path.stat()
    return (_FORMAT, st.st_size, st.st_mtime_ns, rdflib.__version__)


def load_graph(path: str | Path, parse_source: str | None = None) -> Graph:
    """Return the parsed ontology graph, using/refreshing the pickle cache."""
    path = Path(path).resolve()
    cache = path.with_name(path.name + ".graph.pkl")
    key = _key(path)
    try:
        if cache.exists():
            with cache.open("rb") as handle:
                cached_key, graph = pickle.load(handle)
            if cached_key == key:
                return graph
    except Exception:  # corrupt/old cache: just re-parse
        log.warning("Ontology graph cache unreadable; re-parsing", exc_info=True)

    graph = Graph().parse(parse_source or str(path), format="xml")
    try:
        tmp = cache.with_name(cache.name + f".{os.getpid()}.tmp")
        with tmp.open("wb") as handle:
            pickle.dump((key, graph), handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, cache)
    except Exception:
        log.warning("Could not write ontology graph cache", exc_info=True)
    return graph
