# NEXUS Research

A local research-paper explorer for Generative AI, Cloud Computing, and Cybersecurity. It uses the free OpenAlex API. A free personal OpenAlex key is optional and improves rate limits.

## Setup

1. Install Python 3.10 or newer.
2. Open PowerShell in this folder and create a virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

3. Start the backend in one terminal:

   ```powershell
   python backend.py
   ```

4. Start the frontend in a second terminal:

   ```powershell
   python -m streamlit run frontend.py
   ```

Streamlit will open the interface in your browser. The frontend calls the local backend, which fetches live paper metadata from OpenAlex.

## Paper lookup and citation network

The **Paper lookup** workspace accepts a PDF (up to 4 MB, which fits Vercel's request limit), a DOI, or a title. NEXUS reads the PDF's metadata and first two pages (the largest text on page 1 is taken as the title), uses a DOI for an exact OpenAlex lookup whenever possible, and rejects weak title matches rather than guessing. It shows the selected paper, its ten most-cited references, and its ten most-cited citing papers. The full network can be downloaded as CSV.

To improve OpenAlex rate limits, add a free personal key to `.streamlit/secrets.toml`:

```toml
OPENALEX_API_KEY = "your-free-openalex-key"
```

## Enable sign-in with Supabase

1. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`.
2. In Supabase Dashboard → **Project Settings → API**, copy your project URL and **Publishable key** (or legacy `anon` key) into that file. Never use a `service_role` key.
3. In Supabase Dashboard → **SQL Editor**, run all of `database/saved_papers.sql`. This creates both the saved-paper library and private saved-search history with Row Level Security.
4. In Supabase Dashboard → **Authentication → URL Configuration**, set the Site URL and add `http://localhost:8501/**` as a redirect URL (the `/**` is needed: Google/GitHub sign-in returns with extra details in the address). Add your deployed app URL the same way when you deploy.
5. Email/password auth is enabled by default. For Google, create a Google OAuth Web client; for GitHub, create a GitHub OAuth App. In each provider, use Supabase's callback URL: `https://wdojtufgdqmbxzpapefg.supabase.co/auth/v1/callback`. Copy each provider's Client ID and Client Secret into its corresponding Supabase Authentication → Providers page, enable it, and save. These provider secrets belong only in the Google/GitHub and Supabase dashboards—never in this repository.

The app shows the authentication screen until the user signs in.

The **demo workspace** works without an account. With a backend on your own computer it needs no setup. With a hosted backend (for example Vercel), set the same long random `NEXUS_DEMO_KEY` in the backend's environment variables and in the frontend's `secrets.toml`; only apps that send that key can use the demo. The theme picker appears in the sidebar and includes dark, blue, and light modes.

## Current scope

- Live ranked search in the three NEXUS domains
- Paper PDF, DOI, and title lookup with conservative match validation
- Reference and citation-network views with CSV export
- Email/password UI plus prepared Google and GitHub OAuth buttons
- Private saved papers and saved-search history after the Supabase SQL setup
- Dark cyberpunk Streamlit UI

Next additions can include saved CSV datasets, cleaning, analysis charts, Ollama summaries, and Power BI-ready exports.
