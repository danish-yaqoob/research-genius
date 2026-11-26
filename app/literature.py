"""Normalize bibliographic metadata returned by scholarly indexes."""
import json
import os
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode, urlparse
from xml.etree import ElementTree

from .providers import ProviderError, retrieve

ARXIV_LOCK = Lock()
ARXIV_LAST = 0.0


def bibliographic(source, title, authors, year, url, doi=None):
    if not isinstance(title, str) or not title.strip() or not isinstance(url, str):
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return {"source": source, "title": " ".join(title.split()), "authors": [a for a in authors if a],
            "year": year, "url": url, "doi": doi}


def crossref(query):
    params = {"query.bibliographic": query, "rows": 3}
    if os.getenv("CROSSREF_MAILTO"):
        params["mailto"] = os.environ["CROSSREF_MAILTO"]
    response = json.loads(retrieve("https://api.crossref.org/works?" + urlencode(params), timeout=5))
    return [bibliographic("Crossref", (row.get("title") or [""])[0],
                          [" ".join(filter(None, (a.get("given"), a.get("family")))) for a in row.get("author", [])],
                          row.get("issued", {}).get("date-parts", [[None]])[0][0], row.get("URL"), row.get("DOI"))
            for row in response["message"]["items"]]


def openalex(query):
    key = os.getenv("OPENALEX_API_KEY")
    if not key:
        return []
    response = json.loads(retrieve("https://api.openalex.org/works?" +
                                   urlencode({"search": query, "per_page": 3, "api_key": key}), timeout=5))
    return [bibliographic("OpenAlex", row.get("display_name"),
                          [a["author"].get("display_name") for a in row.get("authorships", [])],
                          row.get("publication_year"), row.get("doi") or row.get("id"), row.get("doi"))
            for row in response["results"]]


def arxiv(query):
    global ARXIV_LAST
    terms = {"search_query": 'all:"' + query.replace('"', " ") + '"', "max_results": 3}
    namespace = {"a": "http://www.w3.org/2005/Atom"}
    with ARXIV_LOCK:
        sleep(max(0, 3 - (monotonic() - ARXIV_LAST)))
        ARXIV_LAST = monotonic()
        raw = retrieve("https://export.arxiv.org/api/query?" + urlencode(terms), timeout=5)
    return [bibliographic("arXiv", article.findtext("a:title", namespaces=namespace),
                          [author.text for author in article.findall("a:author/a:name", namespace)],
                          (article.findtext("a:published", default="", namespaces=namespace) or "")[:4],
                          article.findtext("a:id", namespaces=namespace))
            for article in ElementTree.fromstring(raw).findall("a:entry", namespace)]


def semantic_scholar(query):
    key = os.getenv("SEMANTIC_SCHOLAR_API_KEY")
    if not key:
        return []
    response = json.loads(retrieve("https://api.semanticscholar.org/graph/v1/paper/search?" +
                                   urlencode({"query": query, "limit": 3, "fields": "title,authors,year,url,externalIds"}),
                                   {"x-api-key": key}, timeout=5))
    return [bibliographic("Semantic Scholar", row.get("title"), [a.get("name") for a in row.get("authors", [])],
                          row.get("year"), row.get("url"), (row.get("externalIds") or {}).get("DOI"))
            for row in response.get("data", [])]


def lookup(queries, should_continue=lambda: True):
    results, errors, seen = [], [], set()
    services = (crossref, openalex, arxiv, semantic_scholar)
    service_order = (services, (crossref, openalex), (crossref, openalex))
    for query, selected in zip(queries[:3], service_order):
        for service in selected:
            if not should_continue():
                return results, errors
            try:
                for item in service(query[:180]):
                    if item is None:
                        continue
                    key = (item["doi"] or item["url"]).lower().removeprefix("https://doi.org/")
                    if key not in seen:
                        seen.add(key)
                        results.append(item)
            except (OSError, ValueError, TypeError, ProviderError, KeyError, IndexError, ElementTree.ParseError):
                errors.append({"index": service.__name__, "query": query, "message": "Search unavailable."})
    return results, errors

