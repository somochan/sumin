"""NEXUS Research Streamlit interface. Run: python -m streamlit run frontend.py"""
from __future__ import annotations

import html
import os
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pandas as pd
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from supabase import Client, ClientOptions, create_client
from supabase_auth import SyncMemoryStorage

MAX_UPLOAD_MB = 4  # matches the backend limit, which fits Vercel's 4.5 MB request cap
DEMO_MAX_PAPERS = 10
OAUTH_LINK_LIFETIME = 30 * 60  # seconds a generated Google/GitHub link stays usable

THEMES = {
    "Nexus Dark": ("#050609", "#101722", "#eaf6ff", "#90a4b8", "#00f5ff", "#2563eb"),
    "Midnight Blue": ("#071426", "#0d243d", "#edf7ff", "#9bb6cc", "#38bdf8", "#3b82f6"),
    "Light Modern": ("#f5f7fb", "#ffffff", "#172033", "#5e6f82", "#007c91", "#2563eb"),
}
st.set_page_config(page_title="NEXUS Research", page_icon="◈", layout="wide", initial_sidebar_state="expanded")


def setting(name: str) -> str:
    try:
        return str(st.secrets.get(name, os.getenv(name, "")))
    except StreamlitSecretNotFoundError:
        return os.getenv(name, "")


def api_url() -> str:
    return setting("NEXUS_API_URL") or "http://127.0.0.1:5000"


if "theme" not in st.session_state:
    st.session_state.theme = "Nexus Dark"
bg, surface, text, muted, cyan, blue = THEMES[st.session_state.theme]
st.markdown(f"""<style>
:root{{--bg:{bg};--surface:{surface};--text:{text};--muted:{muted};--cyan:{cyan};--blue:{blue}}}
.stApp{{background:radial-gradient(circle at 8% 8%,color-mix(in srgb,var(--blue) 17%,transparent),transparent 32%),radial-gradient(circle at 92% 85%,color-mix(in srgb,var(--cyan) 11%,transparent),transparent 28%),var(--bg);color:var(--text)}}
[data-testid="stHeader"]{{background:transparent}} #MainMenu,footer{{visibility:hidden}} .block-container{{max-width:1180px;padding-top:1.2rem}}
.nav{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid color-mix(in srgb,var(--cyan) 20%,transparent);padding:.5rem 0 1.15rem}}.brand{{font-weight:800;letter-spacing:.16em;color:var(--text)}}.brand b,.eyebrow,.accent{{color:var(--cyan)}}.navsmall,.meta{{color:var(--muted);font-size:.88rem}}.eyebrow{{font-weight:700;letter-spacing:.14em;font-size:.76rem}}
.title{{font-size:clamp(3rem,7vw,5.7rem);line-height:1.02;letter-spacing:-.06em;font-weight:800;margin:.7rem 0 1rem;color:var(--text)}}.title span{{color:var(--cyan);text-shadow:0 0 27px color-mix(in srgb,var(--cyan) 60%,transparent)}}.copy{{color:var(--muted);font-size:1.08rem;line-height:1.7;max-width:38rem}}.chips{{display:flex;gap:.5rem;flex-wrap:wrap;margin-top:1.5rem}}.chip{{padding:.4rem .7rem;border-radius:999px;border:1px solid color-mix(in srgb,var(--cyan) 22%,transparent);color:var(--text);font-size:.8rem}}
.auth,.lookup-card{{background:color-mix(in srgb,var(--surface) 94%,transparent);border:1px solid color-mix(in srgb,var(--cyan) 38%,transparent);box-shadow:0 0 38px color-mix(in srgb,var(--cyan) 12%,transparent);border-radius:20px;padding:1.45rem}}.auth h2,.card h3{{color:var(--text);margin:0}}.auth p{{color:var(--muted)}}
.paper{{background:var(--surface);border:1px solid color-mix(in srgb,var(--cyan) 20%,transparent);border-radius:14px;padding:1.1rem 1.25rem;margin:.7rem 0}}.paper h3{{color:var(--text);margin:0 0 .45rem}}.tag{{color:var(--cyan);font-weight:700}}
.stButton button,.stLinkButton a{{background:var(--blue)!important;color:white!important;border:1px solid color-mix(in srgb,var(--cyan) 45%,transparent)!important;border-radius:9px!important;font-weight:650!important}}.stButton button *,.stLinkButton a *{{color:inherit!important}}
/* Buttons Streamlit draws outside .stButton (Theme menu, form submit, download, file picker) get the same style. */
[data-testid="stPopoverButton"],.stFormSubmitButton button,.stDownloadButton button,[data-testid="stFileUploaderDropzone"] button{{background:var(--blue)!important;color:white!important;border:1px solid color-mix(in srgb,var(--cyan) 45%,transparent)!important;border-radius:9px!important;font-weight:650!important}}
[data-testid="stPopoverButton"] *,.stFormSubmitButton button *,.stDownloadButton button *,[data-testid="stFileUploaderDropzone"] button *{{color:inherit!important}}
/* Streamlit's invisible top toolbar sat over the Theme button; let clicks pass through it except on its own controls. */
[data-testid="stHeader"],[data-testid="stHeader"] *{{pointer-events:none!important}}[data-testid="stHeader"] button,[data-testid="stHeader"] a{{pointer-events:auto!important}}
/* Text that Streamlit colours for its light default, which was unreadable on the dark themes. */
.stApp [data-testid="stWidgetLabel"] p{{color:var(--text)}}.stApp [data-testid="stMetricLabel"] p{{color:var(--muted)}}.stApp [data-testid="stMetricValue"]{{color:var(--text)}}.paper a{{color:var(--cyan)}}
.stApp [data-testid="stTab"]{{color:var(--muted)}}.stApp [data-testid="stTab"][aria-selected="true"]{{color:var(--cyan)}}.stApp [data-testid="stTab"] p{{color:inherit}}.stApp [data-testid="stTab"] .react-aria-SelectionIndicator{{background:var(--cyan)}}
[data-testid="stSidebar"]{{background:var(--surface);border-right:1px solid color-mix(in srgb,var(--cyan) 20%,transparent)}}[data-testid="stSidebar"] h3,[data-testid="stSidebar"] p,[data-testid="stSidebar"] label{{color:var(--text)}}[data-testid="stSidebarCollapseButton"] button{{color:var(--muted)}}
@media(max-width:700px){{.block-container{{padding-left:1rem;padding-right:1rem}}}}
</style>""", unsafe_allow_html=True)


def get_auth() -> tuple[Client | None, str]:
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_KEY")
    if not url or not key:
        return None, ""
    if "supabase_client" not in st.session_state:
        st.session_state.supabase_client = create_client(url, key)
    return st.session_state.supabase_client, setting("AUTH_REDIRECT_URL") or "http://localhost:8501"


@st.cache_resource
def pending_logins() -> tuple[dict[str, tuple[str, float]], threading.Lock]:
    """Server-wide store of PKCE verifiers for Google/GitHub sign-in, keyed by a one-time nonce.

    The provider sends the browser back to a brand-new Streamlit session (the button opens a new tab),
    so the verifier cannot live in the session that started the sign-in.
    """
    return {}, threading.Lock()


def remember_verifier(nonce: str, verifier: str) -> None:
    store, lock = pending_logins()
    now = time.time()
    with lock:
        for old in [n for n, (_, created) in store.items() if now - created > OAUTH_LINK_LIFETIME]:
            del store[old]
        store[nonce] = (verifier, now)


def take_verifier(nonce: str) -> str | None:
    store, lock = pending_logins()
    with lock:
        verifier, created = store.pop(nonce, (None, 0.0))
    return verifier if verifier and time.time() - created <= OAUTH_LINK_LIFETIME else None


def with_query(url: str, **params: str) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    query.update(params)
    # Keep a "/" before "?" so the address matches a Supabase redirect pattern like http://localhost:8501/**
    return urlunsplit(parts._replace(path=parts.path or "/", query=urlencode(query)))


def oauth_links(redirect: str) -> dict[str, str]:
    """Create one Google and one GitHub link per visit (not on every rerun), each with its own verifier."""
    cached = st.session_state.get("oauth_links")
    if cached and time.time() - cached["created"] < OAUTH_LINK_LIFETIME - 60:
        return cached["links"]
    storage = SyncMemoryStorage()
    temp = create_client(setting("SUPABASE_URL"), setting("SUPABASE_KEY"), options=ClientOptions(storage=storage))
    links: dict[str, str] = {}
    for provider in ("google", "github"):
        nonce = secrets.token_urlsafe(16)
        try:
            result = temp.auth.sign_in_with_oauth(
                {"provider": provider, "options": {"redirect_to": with_query(redirect, nexus_login=nonce)}}
            )
        except Exception:
            continue
        verifier = next((v for k, v in storage.storage.items() if k.endswith("-code-verifier")), None)
        if verifier:
            remember_verifier(nonce, verifier)
            links[provider] = result.url
    st.session_state.oauth_links = {"created": time.time(), "links": links}
    return links


def clear_workspace() -> None:
    """Forget everything tied to the previous visitor (results, sign-in), keeping only the theme."""
    for key in list(st.session_state.keys()):
        if key not in {"theme", "supabase_client"}:
            del st.session_state[key]


def save_session(auth_response: object) -> None:
    """Remember who signed in. The tokens stay inside the Supabase client, which refreshes them."""
    session, user = getattr(auth_response, "session", None), getattr(auth_response, "user", None)
    if not session or not user:
        raise ValueError("Supabase did not return a valid sign-in session.")
    clear_workspace()
    metadata = getattr(user, "user_metadata", None) or {}
    st.session_state.user_email = user.email or metadata.get("user_name") or "researcher"


def current_session(client: Client | None):
    """Return a valid Supabase session; get_session() refreshes an expired access token."""
    if client is None or st.session_state.get("demo_mode"):
        return None
    try:
        return client.auth.get_session()
    except Exception:
        return None


def sign_out(message: str | None = None) -> None:
    client = st.session_state.get("supabase_client")
    if client is not None and not st.session_state.get("demo_mode"):
        try:
            client.auth.sign_out()
        except Exception:
            pass  # the local session is cleared either way
    clear_workspace()
    st.session_state.pop("supabase_client", None)
    if message:
        st.session_state.flash = message
    st.rerun()


def nav(signed_in: bool = False) -> None:
    a, b = st.columns([5, 1])
    with a:
        st.markdown("<div class='nav'><div class='brand'><b>◈</b> NEXUS RESEARCH</div><div class='navsmall'>Research intelligence, simplified.</div></div>", unsafe_allow_html=True)
    with b:
        with st.popover("◐ Theme"):
            choice = st.radio("Interface theme", list(THEMES), index=list(THEMES).index(st.session_state.theme))
            if choice != st.session_state.theme:
                st.session_state.theme = choice
                st.rerun()
        if signed_in and st.button("Sign out", use_container_width=True):
            sign_out()


def social(client: Client | None, provider: str, label: str, redirect: str) -> None:
    url = oauth_links(redirect).get(provider) if client is not None else None
    if url:
        st.link_button(label, url, use_container_width=True)
    else:
        st.button(label, disabled=True, use_container_width=True, key=f"disabled_{provider}")


def landing(client: Client | None, redirect: str) -> None:
    nav()
    if flash := st.session_state.pop("flash", None):
        st.info(flash)
    left, right = st.columns([1.2, 0.8], gap="large")
    with left:
        st.markdown("""<div style='padding:4rem 0 2rem'><div class='eyebrow'>RESEARCH, CONNECTED</div><div class='title'>Find the signal.<br/><span>Build the future.</span></div><p class='copy'>NEXUS brings Generative AI, Cloud Computing, and Cybersecurity research into one focused workspace.</p><div class='chips'><span class='chip'>◈ Live research data</span><span class='chip'>⌁ Citation networks</span><span class='chip'>◌ Private workspace</span></div></div>""", unsafe_allow_html=True)
    with right:
        st.markdown("<div style='height:2rem'></div><div class='auth'><h2>◈ Welcome to NEXUS</h2><p>Securely access your research workspace.</p><p class='meta'>✦ Analyze papers · ⌁ Explore citations</p></div>", unsafe_allow_html=True)
        signin, signup = st.tabs(["Sign in", "Create account"])
        with signin:
            with st.form("login"):
                email = st.text_input("Email", placeholder="you@example.com")
                password = st.text_input("Password", type="password")
                sent = st.form_submit_button("Sign in to NEXUS", use_container_width=True)
            if sent:
                if client is None:
                    st.warning("Real sign-in needs Supabase settings. Use demo mode while you configure them.")
                else:
                    try:
                        save_session(client.auth.sign_in_with_password({"email": email.strip(), "password": password}))
                    except Exception as exc:
                        st.error(f"Sign-in failed: {exc}")
                    else:
                        st.rerun()
        with signup:
            with st.form("signup"):
                email = st.text_input("Email", placeholder="you@example.com", key="new_email")
                password = st.text_input("Create password", type="password", key="new_password")
                sent = st.form_submit_button("Create free account", use_container_width=True)
            if sent:
                if client is None:
                    st.warning("Account creation will activate after Supabase is configured.")
                else:
                    try:
                        client.auth.sign_up({"email": email.strip(), "password": password, "options": {"email_redirect_to": redirect}})
                        st.success("Account created. Check your email to confirm it.")
                    except Exception as exc:
                        st.error(f"Account creation failed: {exc}")
        st.markdown("<p class='meta' style='text-align:center'>or continue with</p>", unsafe_allow_html=True)
        g, h = st.columns(2)
        with g:
            social(client, "google", "G  Google", redirect)
        with h:
            social(client, "github", "◉  GitHub", redirect)
        if client is None:
            st.caption("Add Supabase settings to enable real accounts and social sign-in.")
        st.divider()
        if st.button("Explore demo workspace", use_container_width=True):
            clear_workspace()
            st.session_state.user_email = "demo@nexus.local"
            st.session_state.demo_mode = True
            st.rerun()


def callback(client: Client | None) -> None:
    """Finish Google/GitHub sign-in, or welcome back a user who just confirmed their email."""
    params = st.query_params
    if message := params.get("error_description"):
        st.query_params.clear()
        st.error(f"Sign-in was cancelled or failed: {message}")
        return
    code = params.get("code")
    if not client or not code:
        return
    nonce = params.get("nexus_login")
    st.query_params.clear()
    if not nonce:
        # The email confirmation link lands here with ?code=. Supabase has already confirmed the address.
        st.session_state.flash = "Your email is confirmed. Sign in below."
        return
    verifier = take_verifier(nonce)
    if not verifier:
        st.error(
            "This sign-in link has expired or was already used. Choose Google or GitHub again. "
            "If this keeps happening, add your app address with /** (for example http://localhost:8501/**) "
            "to the Supabase redirect URLs."
        )
        return
    try:
        save_session(client.auth.exchange_code_for_session({"auth_code": code, "code_verifier": verifier}))
    except Exception as exc:
        st.error(f"Social sign-in could not finish: {exc}")
        return
    st.rerun()


def api_headers() -> dict[str, str]:
    """Headers for the NEXUS API: the demo key, or a fresh (auto-refreshed) Supabase access token."""
    if st.session_state.get("demo_mode"):
        return {"X-NEXUS-DEMO": setting("NEXUS_DEMO_KEY") or "local"}
    session = current_session(client)
    if session is None:
        sign_out("Your session has ended. Please sign in again.")
    return {"Authorization": f"Bearer {session.access_token}"}


def handle_signed_out(response: requests.Response) -> None:
    """A signed-in user whose session the API rejects is sent back to the sign-in page."""
    if response.status_code == 401 and not st.session_state.get("demo_mode"):
        sign_out("Your session has ended. Please sign in again.")


def api_error(response: requests.Response) -> str:
    try:
        return str(response.json().get("error") or response.text)
    except ValueError:
        return response.text or "The service returned an unexpected response."


def pdf_details(response: requests.Response) -> str:
    """Describe what the backend read from an uploaded PDF, from an error reply."""
    try:
        extracted = response.json().get("input_metadata") or {}
    except (ValueError, AttributeError):
        return ""
    parts = []
    if extracted.get("title"):
        parts.append(f"title “{extracted['title']}”")
    if extracted.get("doi"):
        parts.append(f"DOI {extracted['doi']}")
    return ", ".join(parts) or ("no title or DOI" if extracted else "")


def paper_card(paper: dict, relationship: str | None = None) -> None:
    label = f"<div class='eyebrow'>{html.escape(relationship)}</div>" if relationship else ""
    st.markdown(
        f"""<div class='paper'>{label}<h3>{html.escape(str(paper.get('title') or 'Untitled paper'))}</h3><div class='meta'>{html.escape(str(paper.get('authors') or 'Authors unavailable'))} · {paper.get('year') or 'Year unknown'} · {html.escape(str(paper.get('source') or 'Source unavailable'))}</div><p><span class='tag'>{int(paper.get('citations') or 0):,} citations</span> · Abstract {'available' if paper.get('abstract_available') else 'not indexed'}</p><a href='{html.escape(str(paper.get('url') or '#'), quote=True)}' target='_blank' rel='noopener'>Open paper ↗</a></div>""",
        unsafe_allow_html=True,
    )


def save_papers(client: Client | None, papers: list[dict], domain: str) -> None:
    if client is None or st.session_state.get("demo_mode"):
        st.warning("Sign in with a real Supabase account before saving papers.")
        return
    session = current_session(client)
    if session is None:
        sign_out("Your session has ended. Please sign in again.")
    unique = {(paper.get("openalex_id") or str(paper["id"]).rsplit("/", 1)[-1]): paper for paper in papers}
    try:
        records = [{
            "user_id": session.user.id,
            "openalex_id": openalex_id,
            "title": paper["title"], "authors": paper.get("authors"),
            "publication_year": paper.get("year"), "citations": paper.get("citations", 0),
            "source": paper.get("source"), "paper_url": paper.get("url"), "domain": domain,
        } for openalex_id, paper in unique.items()]
        # Papers already in the library are skipped (ON CONFLICT DO NOTHING), which needs no UPDATE permission.
        client.table("saved_papers").upsert(records, on_conflict="user_id,openalex_id", ignore_duplicates=True).execute()
        st.success(f"Saved {len(records)} papers to your private NEXUS library. Papers already there were kept.")
    except Exception as exc:
        st.error(f"Could not save papers. Run database/saved_papers.sql in Supabase first. Details: {exc}")


def save_search(client: Client | None, search_type: str, *, query: str = "", domain: str = "", doi: str = "", openalex_id: str = "") -> None:
    if client is None or st.session_state.get("demo_mode"):
        st.warning("Sign in with a real account to save history.")
        return
    session = current_session(client)
    if session is None:
        sign_out("Your session has ended. Please sign in again.")
    try:
        client.table("saved_searches").insert({"user_id": session.user.id, "search_type": search_type, "query": query or None, "domain": domain or None, "doi": doi or None, "openalex_id": openalex_id or None}).execute()
        st.success("Saved to your private research history.")
    except Exception as exc:
        st.error(f"Could not save history. Run database/saved_papers.sql in Supabase first. Details: {exc}")


def show_history(client: Client | None) -> None:
    if client is None or st.session_state.get("demo_mode"):
        return
    with st.sidebar.expander("Recent saved searches"):
        try:
            rows = client.table("saved_searches").select("search_type,query,domain,doi,created_at").order("created_at", desc=True).limit(8).execute().data
            if not rows:
                st.caption("No saved searches yet.")
            for row in rows:
                label = row.get("doi") or row.get("query") or row.get("domain") or "Untitled search"
                st.caption(f"{row.get('search_type', '').replace('_', ' ').title()}: {label}")
        except Exception:
            st.caption("History appears after you run the Supabase SQL setup.")


def scanner() -> None:
    with st.sidebar:
        st.markdown("### Scan controls")
        demo = bool(st.session_state.get("demo_mode"))
        domain = st.selectbox("Research domain", ["Generative AI", "Cloud Computing", "Cybersecurity"])
        search = st.text_input("Focus topic", placeholder="e.g. large language models", disabled=demo,
                               help="Sign in with a real account to search a focus topic." if demo else None)
        limit = st.slider("Results", 5, DEMO_MAX_PAPERS if demo else 25, 10, 5)
        if demo:
            st.caption(f"Demo: up to {DEMO_MAX_PAPERS} papers per domain. Sign in for topic search and more results.")
        load = st.button("Scan research", use_container_width=True)
    st.markdown("<div style='padding:2.2rem 0 1rem'><div class='eyebrow'>● RESEARCH SCANNER</div><h1>Explore the research landscape.</h1><p class='copy'>Rank live OpenAlex papers by citation count across the three NEXUS domains.</p></div>", unsafe_allow_html=True)
    if load:
        with st.spinner("Scanning OpenAlex research records..."):
            try:
                response = requests.get(f"{api_url()}/api/papers", params={"domain": domain, "search": "" if demo else search, "limit": limit}, headers=api_headers(), timeout=30)
                handle_signed_out(response)
                if not response.ok:
                    st.error(api_error(response))
                else:
                    data = response.json()
                    st.session_state.scan = {"papers": data["papers"], "query": data["query"], "domain": domain}
            except requests.RequestException as exc:
                st.error(f"The research API is unavailable: {exc}")
    scan = st.session_state.get("scan")
    if not scan:
        st.info("Open the sidebar and select **Scan research** to load live OpenAlex papers.")
        return
    papers = scan["papers"]
    a, b, c = st.columns(3)
    a.metric("Papers loaded", len(papers))
    b.metric("Combined citations", f"{sum(int(p.get('citations') or 0) for p in papers):,}")
    c.metric("Domain", scan["domain"])
    x, y = st.columns(2)
    with x:
        if st.button("✦ Save papers to my library", use_container_width=True):
            save_papers(client, papers, scan["domain"])
    with y:
        if st.button("Save this scan to history", use_container_width=True):
            save_search(client, "domain_scan", query=scan["query"], domain=scan["domain"])
    for paper in papers:
        paper_card(paper)
    st.download_button("Download current results as CSV", pd.DataFrame(papers).to_csv(index=False), "nexus_papers.csv", "text/csv")


def lookup_workspace() -> None:
    st.markdown("<div style='padding:2.2rem 0 1rem'><div class='eyebrow'>◈ PAPER INTELLIGENCE</div><h1>Trace one paper’s research network.</h1><p class='copy'>Upload a PDF or enter a DOI/title. NEXUS verifies its metadata in OpenAlex and maps selected references and citing papers.</p></div>", unsafe_allow_html=True)
    st.markdown("<div class='lookup-card'><h3>Find a paper</h3><p class='meta'>A DOI produces an exact OpenAlex match. A title must closely match before NEXUS shows a result.</p></div>", unsafe_allow_html=True)
    upload, details = st.columns([1, 1])
    with upload:
        uploaded_pdf = st.file_uploader("Upload a research-paper PDF", type=["pdf"], help=f"PDF only, maximum {MAX_UPLOAD_MB} MB. NEXUS reads the PDF's details and first two pages to find its DOI and title.")
    with details:
        manual_doi = st.text_input("DOI (optional)", placeholder="10.1000/example.123")
        manual_title = st.text_input("Paper title (optional)", placeholder="Exact paper title")
    if st.button("Analyze paper", type="primary", use_container_width=True):
        if uploaded_pdf is not None and uploaded_pdf.size > MAX_UPLOAD_MB * 1024 * 1024:
            st.error(f"That PDF is larger than {MAX_UPLOAD_MB} MB. Type its DOI or title instead.")
            st.stop()
        with st.spinner("Verifying paper metadata and citation relationships..."):
            try:
                if uploaded_pdf is not None:
                    files = {"file": (uploaded_pdf.name, uploaded_pdf.getvalue(), "application/pdf")}
                    response = requests.post(f"{api_url()}/api/paper-upload", headers=api_headers(), data={"doi": manual_doi, "title": manual_title}, files=files, timeout=60)
                else:
                    response = requests.post(f"{api_url()}/api/paper-lookup", headers=api_headers(), json={"doi": manual_doi, "title": manual_title}, timeout=60)
                handle_signed_out(response)
                if not response.ok:
                    st.error(api_error(response))
                    st.session_state.pop("lookup", None)
                    read = pdf_details(response)
                    if read:
                        st.caption(f"Read from the PDF: {read}. Correct it in the DOI or title box and try again.")
                else:
                    st.session_state.lookup = response.json()
            except requests.RequestException as exc:
                st.error(f"The paper service is unavailable: {exc}")
    result = st.session_state.get("lookup")
    if not result:
        st.info("Upload a PDF, or add a DOI/title, then select **Analyze paper**.")
        return
    extracted = result.get("input_metadata") or {}
    if extracted:
        bits = [f"File: {extracted.get('filename', 'PDF')}" ]
        if extracted.get("doi"):
            bits.append(f"DOI found: {extracted['doi']}")
        elif extracted.get("title"):
            bits.append("No DOI found; a close title match was verified")
        st.caption(" · ".join(bits))
    match_label = "Exact DOI match" if result.get("match_type") == "doi" else "Close title match — verify the DOI when possible"
    st.success(match_label)
    if result.get("warning"):
        st.warning(result["warning"])
    paper = result["paper"]
    paper_card(paper, "VERIFIED OPENALEX RECORD")
    references, citing = result.get("references", []), result.get("citing_papers", [])
    st.markdown("### Citation network")
    r, c = st.columns(2)
    with r:
        st.metric("References loaded", len(references))
        for item in references:
            paper_card(item, "REFERENCES")
    with c:
        st.metric("Citing papers loaded", len(citing))
        for item in citing:
            paper_card(item, "CITED BY")
    all_rows = ([{"relationship": "selected paper", **paper}] + [{"relationship": "reference", **item} for item in references] + [{"relationship": "cited by", **item} for item in citing])
    a, b, d = st.columns(3)
    with a:
        if st.button("Save network to library", use_container_width=True):
            save_papers(client, [paper, *references, *citing], "Paper lookup")
    with b:
        if st.button("Save lookup to history", use_container_width=True):
            save_search(client, "paper_lookup", query=paper.get("title", ""), doi=paper.get("doi", ""), openalex_id=paper.get("openalex_id", ""))
    with d:
        st.download_button("Download network CSV", pd.DataFrame(all_rows).to_csv(index=False), "nexus_paper_network.csv", "text/csv", use_container_width=True)


def dashboard() -> None:
    nav(True)
    with st.sidebar:
        st.markdown("### NEXUS workspace")
        workspace = st.radio("Choose a tool", ["Research scanner", "Paper lookup"], label_visibility="collapsed")
    show_history(client)
    if workspace == "Research scanner":
        scanner()
    else:
        lookup_workspace()


client, redirect_url = get_auth()
callback(client)
if "user_email" not in st.session_state:
    landing(client, redirect_url)
    st.stop()
dashboard()
