"""Flask API for NEXUS Research.

Run locally with: python backend.py
"""

from __future__ import annotations

import hmac
import os
import re
import tomllib
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

import requests
from flask import Flask, g, jsonify, request

from paper_reader import PaperReadError, read_paper

app = Flask(__name__)

OPENALEX_URL = "https://api.openalex.org/works"
# Vercel rejects request bodies over 4.5 MB, so keep uploads safely under that.
MAX_UPLOAD_BYTES = 4 * 1024 * 1024
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES + 64 * 1024  # room for the form fields
TITLE_MATCH = 0.82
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
        try:
            settings = tomllib.loads(secrets_file.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, OSError):
            return ""  # a typo in secrets.toml should not take the whole API down
        return str(settings.get(name, "") or "")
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
    """Let Supabase Auth validate the caller's access token server-side (once per request)."""
    if "user" not in g:
        g.user = _fetch_user()
    return g.user


def _fetch_user() -> dict | None:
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
    except (requests.RequestException, ValueError):
        return None


def is_demo_request() -> bool:
    """Allow read-only demo requests from the NEXUS Streamlit app.

    With NEXUS_DEMO_KEY set (for a hosted backend such as Vercel), the app must send that shared key.
    Without it, only an app running on this same computer may use the demo.
    """
    sent = request.headers.get("X-NEXUS-DEMO", "")
    demo_key = load_setting("NEXUS_DEMO_KEY")
    if demo_key:
        return hmac.compare_digest(sent.encode(), demo_key.encode())
    return sent == "local" and request.remote_addr in {"127.0.0.1", "::1"}


def caller_is_allowed() -> bool:
    return bool(authenticated_user()) or is_demo_request()


def openalex_json(response: requests.Response) -> dict | None:
    """Parse an OpenAlex reply, or return None if it is not the JSON object we expect."""
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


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
    # OpenAlex sometimes sends null for an author, a location or a list; treat those as missing.
    authors = [
        ((authorship or {}).get("author") or {}).get("display_name") or "Unknown author"
        for authorship in (work.get("authorships") or [])[:3]
    ]
    work_id = str(work.get("id") or "")
    return {
        "id": work_id,
        "openalex_id": work_id.rsplit("/", 1)[-1],
        "title": work.get("title") or "Untitled paper",
        "year": work.get("publication_year"),
        "citations": work.get("cited_by_count") or 0,
        "authors": ", ".join(authors) or "Authors unavailable",
        "source": (((work.get("primary_location") or {}).get("source") or {}).get("display_name"))
        or "Source unavailable",
        "url": work.get("doi") or work_id,
        "doi": (work.get("doi") or "").removeprefix("https://doi.org/"),
        "abstract_available": bool(work.get("abstract_inverted_index")),
    }


def normalise_doi(value: str) -> str:
    """Clean a DOI the user typed (a bare DOI, a doi.org link or "doi:...")."""
    value = value.strip()
    value = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", value, flags=re.IGNORECASE)
    match = DOI_PATTERN.search(value)
    return match.group(1).rstrip(".,;:)])}") if match else ""


def title_similarity(left: str, right: str) -> float:
    clean = lambda text: re.sub(r"\W+", " ", text.casefold()).strip()
    return SequenceMatcher(None, clean(left), clean(right)).ratio()


def extract_pdf_metadata(uploaded_file: object) -> tuple[dict, str | None]:
    """Read the paper's DOI and title from the PDF's metadata and first two pages."""
    filename = str(getattr(uploaded_file, "filename", ""))
    if not filename.lower().endswith(".pdf"):
        return {}, "Please upload a PDF file."
    data = uploaded_file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return {}, "PDF is too large. The limit is 4 MB. Type the paper's DOI or title instead."
    try:
        details = read_paper(data)
    except PaperReadError:
        return {}, "This file could not be read as a PDF. If it is password-protected, type its DOI or title instead."
    return {"filename": filename, "title": (details.title or "")[:500], "doi": details.doi or ""}, None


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
        work = openalex_json(response) if response.ok else None
        if work is None:
            return None, None, ({"error": "OpenAlex could not look up that DOI."}, 502)
        return work, "doi", None

    if not title.strip():
        return None, None, ({"error": "Add a DOI or title, or upload a readable PDF."}, 400)
    try:
        response = requests.get(
            OPENALEX_URL,
            params=openalex_params(search=title, **{"per-page": 5}),
            timeout=15,
        )
    except requests.RequestException:
        return None, None, ({"error": "Could not reach OpenAlex. Try again shortly."}, 502)
    error = openalex_error(response)
    if error:
        return None, None, error
    data = openalex_json(response) if response.ok else None
    if data is None:
        return None, None, ({"error": "OpenAlex could not search for that title."}, 502)
    # The best match is not always ranked first, so compare the top few and keep the closest one.
    scored = [
        (title_similarity(title, str(item.get("title") or "")), item)
        for item in data.get("results") or []
        if isinstance(item, dict)
    ]
    best_score, best = max(scored, key=lambda pair: pair[0], default=(0.0, None))
    if best is None or best_score < TITLE_MATCH:
        return None, None, ({"error": "No close OpenAlex title match was found. Try the paper DOI for an exact result."}, 404)
    return best, "title", None


def related_works(work: dict) -> tuple[list[dict], list[dict], str | None]:
    """Return the most-cited references and citing papers, two OpenAlex requests in total.

    If either list cannot be loaded, the paper is still shown, with a warning instead of the list.
    """
    work_id = str(work.get("id") or "").rsplit("/", 1)[-1]
    reference_ids = [str(ref).rsplit("/", 1)[-1] for ref in (work.get("referenced_works") or [])]
    # OpenAlex accepts up to 100 ids in one filter.
    lists = {
        "references": f"openalex:{'|'.join(reference_ids[:100])}" if reference_ids else None,
        "citing papers": f"cites:{work_id}" if work_id else None,
    }
    results: dict[str, list[dict]] = {}
    failed: list[str] = []
    for name, filter_value in lists.items():
        results[name] = []
        if not filter_value:
            continue
        try:
            response = requests.get(
                OPENALEX_URL,
                params=openalex_params(filter=filter_value, sort="cited_by_count:desc", **{"per-page": MAX_RELATED_PAPERS}),
                timeout=15,
            )
        except requests.RequestException:
            failed.append(name)
            continue
        data = openalex_json(response) if response.ok else None
        if data is None:
            failed.append(name)
            continue
        results[name] = [format_work(item) for item in data.get("results") or [] if isinstance(item, dict)]
    warning = f"The paper was found, but its {' and '.join(failed)} could not be loaded. Try again shortly." if failed else None
    return results["references"], results["citing papers"], warning


def lookup_response(doi: str, title: str, extracted: dict | None = None) -> tuple:
    doi = normalise_doi(doi)
    work, match_type, error = fetch_work(doi, title)
    if error and doi and error[1] == 404 and title.strip():
        # The DOI is unknown to OpenAlex (or was misread from the PDF); try the title instead.
        work, match_type, error = fetch_work("", title)
    if error:
        body = dict(error[0])
        if extracted:
            body["input_metadata"] = extracted  # show what was read from the PDF, to help the user retry
        return jsonify(body), error[1]
    references, citing_papers, warning = related_works(work)
    return jsonify({
        "match_type": match_type,
        "input_metadata": extracted or {},
        "paper": format_work(work),
        "references": references,
        "citing_papers": citing_papers,
        "warning": warning,
    }), 200


@app.get("/api/health")
def health() -> tuple:
    return jsonify({"status": "ok", "service": "NEXUS Research API"}), 200


@app.get("/api/papers")
def get_papers() -> tuple:
    if not caller_is_allowed():
        return jsonify({"error": "Sign in is required."}), 401
    is_demo = not authenticated_user()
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
    data = openalex_json(response) if response.ok else None
    if data is None:
        return jsonify({"error": "OpenAlex could not load papers."}), 502
    return jsonify({
        "domain": domain,
        "query": query,
        "papers": [format_work(work) for work in data.get("results") or [] if isinstance(work, dict)],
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


@app.errorhandler(413)
def upload_too_large(_exc) -> tuple:
    return jsonify({"error": "PDF is too large. The limit is 4 MB. Type the paper's DOI or title instead."}), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
