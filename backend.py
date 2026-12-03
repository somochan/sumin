"""Flask API for NEXUS Research.

Run locally with: python backend.py
"""

from __future__ import annotations

import os
import re
import tomllib
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Flask, jsonify, request
from pypdf import PdfReader

app = Flask(__name__)

OPENALEX_URL = "https://api.openalex.org/works"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_RELATED_PAPERS = 10
DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]+)\b", re.IGNORECASE)
ALLOWED_DOMAINS = {
    "Generative AI": "generative artificial intelligence",
    "Cloud Computing": "cloud computing",
    "Cybersecurity": "cybersecurity",
}


def load_setting(name: str) -> str:
    """Read an environment variable first, then local Streamlit secrets."""
    value = os.getenv(name, "")
    if value:
        return value
    secrets_file = Path(__file__).parent / ".streamlit" / "secrets.toml"
    if secrets_file.exists():
        settings = tomllib.loads(secrets_file.read_text(encoding="utf-8"))
        return str(settings.get(name, ""))
    return ""


def load_supabase_settings() -> tuple[str, str]:
    """Load local settings without exposing a key in API responses."""
    return load_setting("SUPABASE_URL"), load_setting("SUPABASE_KEY")


def openalex_params(**params: object) -> dict[str, object]:
    """Add the optional personal OpenAlex key without returning it to users."""
    api_key = load_setting("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key
    return params


def authenticated_user() -> dict | None:
    """Let Supabase Auth validate the caller's access token server-side."""
    url, key = load_supabase_settings()
    token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not url or not key or not token:
        return None
    try:
        response = requests.get(
            f"{url}/auth/v1/user",
            headers={"apikey": key, "Authorization": f"Bearer {token}"},
            timeout=10,
        )
        return response.json() if response.ok else None
    except requests.RequestException:
        return None


def is_local_demo_request() -> bool:
    """Allow read-only demo requests only from this computer's Streamlit app."""
    return (
        request.headers.get("X-NEXUS-DEMO") == "local"
        and request.remote_addr in {"127.0.0.1", "::1"}
    )


def caller_is_allowed() -> bool:
    return bool(authenticated_user()) or is_local_demo_request()


def openalex_error(response: requests.Response) -> tuple[dict, int] | None:
    if response.status_code == 429:
        return {
            "error": "OpenAlex rate limit reached. Add a free OPENALEX_API_KEY or try again later."
        }, 429
    if response.status_code >= 500:
        return {"error": "OpenAlex is temporarily unavailable. Try again shortly."}, 502
    return None


def format_work(work: dict) -> dict:
    """Keep only verified fields the frontend needs from an OpenAlex work."""
    authors = [
        author.get("author", {}).get("display_name", "Unknown author")
        for author in work.get("authorships", [])[:3]
    ]
    work_id = str(work.get("id") or "")
    return {
        "id": work_id,
        "openalex_id": work_id.rsplit("/", 1)[-1],
        "title": work.get("title") or "Untitled paper",
        "year": work.get("publication_year"),
        "citations": work.get("cited_by_count", 0),
        "authors": ", ".join(authors) or "Authors unavailable",
        "source": (((work.get("primary_location") or {}).get("source") or {}).get("display_name"))
        or "Source unavailable",
        "url": work.get("doi") or work_id,
        "doi": (work.get("doi") or "").removeprefix("https://doi.org/"),
        "abstract_available": bool(work.get("abstract_inverted_index")),
    }


def normalise_doi(value: str) -> str:
    value = value.strip()
    value = re.sub(r"^https?://(dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)
    match = DOI_PATTERN.search(value)
    return match.group(1).rstrip(".,;:)])}") if match else ""


def title_similarity(left: str, right: str) -> float:
    clean = lambda text: re.sub(r"\W+", " ", text.casefold()).strip()
    return SequenceMatcher(None, clean(left), clean(right)).ratio()


def extract_pdf_metadata(uploaded_file: object) -> tuple[dict, str | None]:
    """Extract basic bibliographic clues from the first three PDF pages only."""
    filename = str(getattr(uploaded_file, "filename", ""))
    if not filename.lower().endswith(".pdf"):
        return {}, "Please upload a PDF file."
    if (request.content_length or 0) > MAX_UPLOAD_BYTES:
        return {}, "PDF is too large. The limit is 10 MB."
    try:
        reader = PdfReader(uploaded_file)
        if reader.is_encrypted:
            return {}, "This PDF is password-protected and cannot be read."
        metadata = reader.metadata or {}
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:3])[:20000]
    except Exception:
        return {}, "This file could not be read as a research-paper PDF."

    lines = [line.strip() for line in text.splitlines() if len(line.strip()) >= 12]
    metadata_title = str(getattr(metadata, "title", "") or "").strip()
    metadata_author = str(getattr(metadata, "author", "") or "").strip()
    title = metadata_title if len(metadata_title) >= 8 else (lines[0] if lines else "")
    return {
        "filename": filename,
        "title": title[:500],
        "authors": metadata_author[:500],
        "doi": normalise_doi(text),
    }, None


def fetch_work(doi: str, title: str) -> tuple[dict | None, str | None, tuple[dict, int] | None]:
    """Retrieve a DOI record or a conservative title match from OpenAlex."""
    if doi:
        url = f"{OPENALEX_URL}/https://doi.org/{quote(doi, safe='/')}"
        try:
            response = requests.get(url, params=openalex_params(), timeout=15)
        except requests.RequestException:
            return None, None, ({"error": "Could not reach OpenAlex. Try again shortly."}, 502)
        error = openalex_error(response)
        if error:
            return None, None, error
        if response.status_code == 404:
            return None, None, ({"error": "No OpenAlex record was found for that DOI."}, 404)
        if not response.ok:
            return None, None, ({"error": "OpenAlex could not look up that DOI."}, 502)
        return response.json(), "doi", None

    if not title.strip():
        return None, None, ({"error": "Add a DOI or title, or upload a readable PDF."}, 400)
    try:
        response = requests.get(
            OPENALEX_URL,
            params=openalex_params(search=title, **{"per-page": 1}),
            timeout=15,
        )
    except requests.RequestException:
        return None, None, ({"error": "Could not reach OpenAlex. Try again shortly."}, 502)
    error = openalex_error(response)
    if error:
        return None, None, error
    if not response.ok:
        return None, None, ({"error": "OpenAlex could not search for that title."}, 502)
    results = response.json().get("results", [])
    if not results or title_similarity(title, str(results[0].get("title") or "")) < 0.82:
        return None, None, ({"error": "No close OpenAlex title match was found. Try the paper DOI for an exact result."}, 404)
    return results[0], "title", None


def related_works(work: dict) -> tuple[list[dict], list[dict], tuple[dict, int] | None]:
    """Return a small, readable set of outgoing and incoming OpenAlex citations."""
    work_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    reference_ids = [str(ref).rsplit("/", 1)[-1] for ref in work.get("referenced_works", [])[:MAX_RELATED_PAPERS]]
    references: list[dict] = []
    for reference_id in reference_ids:
        try:
            response = requests.get(f"{OPENALEX_URL}/{reference_id}", params=openalex_params(), timeout=15)
        except requests.RequestException:
            continue
        if response.ok:
            references.append(format_work(response.json()))

    try:
        response = requests.get(
            OPENALEX_URL,
            params=openalex_params(filter=f"cites:{work_id}", **{"per-page": MAX_RELATED_PAPERS}, sort="cited_by_count:desc"),
            timeout=15,
        )
    except requests.RequestException:
        return references, [], ({"error": "Paper found, but citing papers could not be loaded."}, 502)
    error = openalex_error(response)
    if error:
        return references, [], error
    if not response.ok:
        return references, [], ({"error": "Paper found, but citing papers could not be loaded."}, 502)
    return references, [format_work(item) for item in response.json().get("results", [])], None


def lookup_response(doi: str, title: str, extracted: dict | None = None) -> tuple:
    work, match_type, error = fetch_work(normalise_doi(doi), title)
    if error:
        return jsonify(error[0]), error[1]
    references, citing_papers, related_error = related_works(work)
    if related_error:
        return jsonify(related_error[0]), related_error[1]
    return jsonify({
        "match_type": match_type,
        "input_metadata": extracted or {},
        "paper": format_work(work),
        "references": references,
        "citing_papers": citing_papers,
    }), 200


@app.get("/api/health")
def health() -> tuple:
    return jsonify({"status": "ok", "service": "NEXUS Research API"}), 200


@app.get("/api/papers")
def get_papers() -> tuple:
    if not caller_is_allowed():
        return jsonify({"error": "Sign in is required."}), 401
    is_demo = is_local_demo_request() and not authenticated_user()
    domain = request.args.get("domain", "Generative AI")
    search = request.args.get("search", "").strip()
    try:
        limit = min(max(int(request.args.get("limit", 10)), 1), 25)
    except ValueError:
        return jsonify({"error": "limit must be a number"}), 400
    if domain not in ALLOWED_DOMAINS:
        return jsonify({"error": "Invalid research domain."}), 400
    if is_demo and (search or limit > 10):
        return jsonify({"error": "Demo access supports up to 10 domain papers only."}), 403

    query = search or ALLOWED_DOMAINS[domain]
    try:
        response = requests.get(
            OPENALEX_URL,
            params=openalex_params(search=query, **{"per-page": limit}, sort="cited_by_count:desc"),
            timeout=15,
        )
    except requests.RequestException:
        return jsonify({"error": "Could not reach OpenAlex. Try again shortly."}), 502
    error = openalex_error(response)
    if error:
        return jsonify(error[0]), error[1]
    if not response.ok:
        return jsonify({"error": "OpenAlex could not load papers."}), 502
    return jsonify({
        "domain": domain,
        "query": query,
        "papers": [format_work(work) for work in response.json().get("results", [])],
    }), 200


@app.post("/api/paper-lookup")
def paper_lookup() -> tuple:
    if not caller_is_allowed():
        return jsonify({"error": "Sign in is required."}), 401
    payload = request.get_json(silent=True) or {}
    return lookup_response(str(payload.get("doi") or ""), str(payload.get("title") or ""))


@app.post("/api/paper-upload")
def paper_upload() -> tuple:
    if not caller_is_allowed():
        return jsonify({"error": "Sign in is required."}), 401
    uploaded_file = request.files.get("file")
    if uploaded_file is None:
        return jsonify({"error": "Choose a PDF file first."}), 400
    extracted, extraction_error = extract_pdf_metadata(uploaded_file)
    if extraction_error:
        return jsonify({"error": extraction_error}), 400
    manual_doi = str(request.form.get("doi") or "")
    manual_title = str(request.form.get("title") or "")
    return lookup_response(manual_doi or str(extracted.get("doi") or ""), manual_title or str(extracted.get("title") or ""), extracted)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
