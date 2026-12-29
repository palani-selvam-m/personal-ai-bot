create extension if not exists vector;

create table memories (
    id uuid primary key default gen_random_uuid(),
    owner text not null,
    kind text not null check (kind in ('rule', 'fact', 'playbook')),
    title text not null default '',
    use_when text not null default '',
    content text not null,
    -- Of the title and use_when for a playbook, of the content for a fact. Rules always apply.
    -- No index: comparing a few hundred rows is instant, and exact.
    embedding vector(1536) check (kind = 'rule' or embedding is not null),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index memories_owner on memories (owner, kind);

create table conversations (
    id uuid primary key,
    owner text not null,
    title text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index conversations_owner on conversations (owner, updated_at desc);

create table messages (
    id bigint generated always as identity primary key,
    conversation_id uuid not null references conversations (id) on delete cascade,
    role text not null check (role in ('user', 'assistant')),
    content text not null,
    tools_used text[] not null default '{}',
    warnings text[] not null default '{}',
    created_at timestamptz not null default now()
);
create index messages_conversation on messages (conversation_id, id);

-- Supabase offers every table through a public API. With row-level security on and no policy,
-- that API sees nothing; the app connects as the tables' owner, which this does not limit.
alter table memories enable row level security;
alter table conversations enable row level security;
alter table messages enable row level security;
