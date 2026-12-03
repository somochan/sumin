"""NEXUS Research Streamlit interface. Run: python -m streamlit run frontend.py"""
from __future__ import annotations

import html
import os

import pandas as pd
import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError
from supabase import Client, create_client

THEMES = {
    "Nexus Dark": ("#050609", "#101722", "#eaf6ff", "#90a4b8", "#00f5ff", "#2563eb"),
    "Midnight Blue": ("#071426", "#0d243d", "#edf7ff", "#9bb6cc", "#38bdf8", "#3b82f6"),
    "Light Modern": ("#f5f7fb", "#ffffff", "#172033", "#5e6f82", "#007c91", "#2563eb"),
}
st.set_page_config(page_title="NEXUS Research", page_icon="◈", layout="wide", initial_sidebar_state="collapsed")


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
.stButton button,.stLinkButton a{{background:var(--blue)!important;color:white!important;border:1px solid color-mix(in srgb,var(--cyan) 45%,transparent)!important;border-radius:9px!important;font-weight:650!important}}button[data-baseweb="tab"]{{color:var(--muted)}}button[data-baseweb="tab"][aria-selected="true"]{{color:var(--cyan)}}
@media(max-width:700px){{.block-container{{padding-left:1rem;padding-right:1rem}}}}
</style>""", unsafe_allow_html=True)


def get_auth() -> tuple[Client | None, str]:
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_KEY")
    if not url or not key:
        return None, ""
    if "supabase_client" not in st.session_state:
        st.session_state.supabase_client = create_client(url, key)
    return st.session_state.supabase_client, setting("AUTH_REDIRECT_URL") or "http://localhost:8501"


def save_session(auth_response: object) -> None:
    session, user = getattr(auth_response, "session", None), getattr(auth_response, "user", None)
    if not session or not user:
        raise ValueError("Supabase did not return a valid sign-in session.")
    st.session_state.user_email = user.email
    st.session_state.access_token = session.access_token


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
            client, _ = get_auth()
            if client:
                client.auth.sign_out()
            for key in ("user_email", "access_token", "demo_mode"):
                st.session_state.pop(key, None)
            st.rerun()


def social(client: Client | None, provider: str, label: str, redirect: str) -> None:
    if client is None:
        st.button(label, disabled=True, use_container_width=True, key=f"missing_{provider}")
        return
    try:
        result = client.auth.sign_in_with_oauth({"provider": provider, "options": {"redirect_to": redirect}})
        st.link_button(label, result.url, use_container_width=True)
    except Exception:
        st.button(label, disabled=True, use_container_width=True, key=f"disabled_{provider}")


def landing(client: Client | None, redirect: str) -> None:
    nav()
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
                        save_session(client.auth.sign_in_with_password({"email": email, "password": password}))
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Sign-in failed: {exc}")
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
                        client.auth.sign_up({"email": email, "password": password, "options": {"email_redirect_to": redirect}})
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
            st.session_state.user_email = "demo@nexus.local"
            st.session_state.demo_mode = True
            st.rerun()


def callback(client: Client | None) -> None:
    if client and (code := st.query_params.get("code")):
        try:
            save_session(client.auth.exchange_code_for_session({"auth_code": code}))
            st.query_params.clear()
            st.rerun()
        except Exception as exc:
            st.error(f"Social sign-in could not finish: {exc}")


def api_headers() -> dict[str, str]:
    headers = {"Authorization": f"Bearer {st.session_state.get('access_token', '')}"}
    if st.session_state.get("demo_mode"):
        headers["X-NEXUS-DEMO"] = "local"
    return headers


def api_error(response: requests.Response) -> str:
    try:
        return str(response.json().get("error") or response.text)
    except ValueError:
        return response.text or "The service returned an unexpected response."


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
    try:
        user = client.auth.get_user().user
        records = [{
            "user_id": user.id,
            "openalex_id": paper.get("openalex_id") or str(paper["id"]).rsplit("/", 1)[-1],
            "title": paper["title"], "authors": paper.get("authors"),
            "publication_year": paper.get("year"), "citations": paper.get("citations", 0),
            "source": paper.get("source"), "paper_url": paper.get("url"), "domain": domain,
        } for paper in papers]
        client.table("saved_papers").upsert(records, on_conflict="user_id,openalex_id").execute()
        st.success(f"Saved {len(records)} papers to your private NEXUS library.")
    except Exception as exc:
        st.error(f"Could not save papers. Run database/saved_papers.sql in Supabase first. Details: {exc}")


def save_search(client: Client | None, search_type: str, *, query: str = "", domain: str = "", doi: str = "", openalex_id: str = "") -> None:
    if client is None or st.session_state.get("demo_mode"):
        st.warning("Sign in with a real account to save history.")
        return
    try:
        user = client.auth.get_user().user
        client.table("saved_searches").insert({"user_id": user.id, "search_type": search_type, "query": query or None, "domain": domain or None, "doi": doi or None, "openalex_id": openalex_id or None}).execute()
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
        domain = st.selectbox("Research domain", ["Generative AI", "Cloud Computing", "Cybersecurity"])
        search = st.text_input("Focus topic", placeholder="e.g. large language models")
        limit = st.slider("Results", 5, 25, 10, 5)
        load = st.button("Scan research", use_container_width=True)
    st.markdown("<div style='padding:2.2rem 0 1rem'><div class='eyebrow'>● RESEARCH SCANNER</div><h1>Explore the research landscape.</h1><p class='copy'>Rank live OpenAlex papers by citation count across the three NEXUS domains.</p></div>", unsafe_allow_html=True)
    if load:
        with st.spinner("Scanning OpenAlex research records..."):
            try:
                response = requests.get(f"{api_url()}/api/papers", params={"domain": domain, "search": search, "limit": limit}, headers=api_headers(), timeout=30)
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
        uploaded_pdf = st.file_uploader("Upload a research-paper PDF", type=["pdf"], help="PDF only, maximum 10 MB. NEXUS reads basic metadata and the first three pages to locate a DOI/title.")
    with details:
        manual_doi = st.text_input("DOI (optional)", placeholder="10.1000/example.123")
        manual_title = st.text_input("Paper title (optional)", placeholder="Exact paper title")
    if st.button("Analyze paper", type="primary", use_container_width=True):
        with st.spinner("Verifying paper metadata and citation relationships..."):
            try:
                if uploaded_pdf is not None:
                    files = {"file": (uploaded_pdf.name, uploaded_pdf.getvalue(), "application/pdf")}
                    response = requests.post(f"{api_url()}/api/paper-upload", headers=api_headers(), data={"doi": manual_doi, "title": manual_title}, files=files, timeout=60)
                else:
                    response = requests.post(f"{api_url()}/api/paper-lookup", headers=api_headers(), json={"doi": manual_doi, "title": manual_title}, timeout=60)
                if not response.ok:
                    st.error(api_error(response))
                    st.session_state.pop("lookup", None)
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
