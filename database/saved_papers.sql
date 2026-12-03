-- Run once in Supabase Dashboard > SQL Editor.
-- It is safe to run again: each authenticated user can access only their own rows.

create table if not exists public.saved_papers (
    id bigint generated always as identity primary key,
    user_id uuid not null references auth.users(id) on delete cascade,
    openalex_id text not null,
    title text not null,
    authors text,
    publication_year smallint,
    citations integer not null default 0 check (citations >= 0),
    source text,
    paper_url text,
    domain text not null,
    saved_at timestamptz not null default now(),
    unique (user_id, openalex_id)
);

create table if not exists public.saved_searches (
    id bigint generated always as identity primary key,
    user_id uuid not null references auth.users(id) on delete cascade,
    search_type text not null check (search_type in ('domain_scan', 'paper_lookup')),
    query text,
    domain text,
    doi text,
    openalex_id text,
    created_at timestamptz not null default now()
);

create index if not exists saved_papers_user_saved_at_idx
    on public.saved_papers (user_id, saved_at desc);
create index if not exists saved_searches_user_created_at_idx
    on public.saved_searches (user_id, created_at desc);

alter table public.saved_papers enable row level security;
alter table public.saved_searches enable row level security;

grant select, insert, delete on public.saved_papers to authenticated;
grant select, insert, delete on public.saved_searches to authenticated;

drop policy if exists "Users can read their saved papers" on public.saved_papers;
drop policy if exists "Users can save their own papers" on public.saved_papers;
drop policy if exists "Users can delete their own papers" on public.saved_papers;
create policy "Users can read their saved papers" on public.saved_papers for select to authenticated using ((select auth.uid()) = user_id);
create policy "Users can save their own papers" on public.saved_papers for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "Users can delete their own papers" on public.saved_papers for delete to authenticated using ((select auth.uid()) = user_id);

drop policy if exists "Users can read their saved searches" on public.saved_searches;
drop policy if exists "Users can save their own searches" on public.saved_searches;
drop policy if exists "Users can delete their own searches" on public.saved_searches;
create policy "Users can read their saved searches" on public.saved_searches for select to authenticated using ((select auth.uid()) = user_id);
create policy "Users can save their own searches" on public.saved_searches for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "Users can delete their own searches" on public.saved_searches for delete to authenticated using ((select auth.uid()) = user_id);
