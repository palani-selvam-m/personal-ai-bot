-- One person's bot asking another's: who they are, what each shares, and what waits for them.
create table agents (
    owner text primary key,
    id uuid not null unique default gen_random_uuid(),  -- its address, which says nothing about it
    name text not null default '',
    role text not null default '',
    projects text[] not null default '{}',
    updated_at timestamptz not null default now()
);

create table sharing (
    owner text not null,
    request text not null,
    choice text not null check (choice in ('off', 'ask', 'allow')),
    primary key (owner, request)
);

create table bot_requests (
    id uuid primary key,  -- made from the asker and their key, so a question exists only once
    requester text not null,
    owner text not null,
    topics text[] not null,
    question text not null,
    draft text not null default '',
    note text not null default '',
    answer text not null default '',
    status text not null default 'drafting' check (
        status in ('drafting', 'pending', 'answered', 'rejected', 'withdrawn', 'expired')
    ),
    created_at timestamptz not null default now(),
    decided_at timestamptz,
    expires_at timestamptz not null
);
create index bot_requests_owner on bot_requests (owner, status);

-- Who asked whom about what, and what came of it. Never the question or the answer.
create table access_log (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    requester text not null,
    owner text not null,
    request text not null,
    outcome text not null
);
create index access_log_owner on access_log (owner, id desc);

alter table jobs drop constraint jobs_kind_check;
alter table jobs add constraint jobs_kind_check
    check (kind in ('ask', 'watch', 'schedule', 'colleague'));

alter table agents enable row level security;
alter table sharing enable row level security;
alter table bot_requests enable row level security;
alter table access_log enable row level security;
