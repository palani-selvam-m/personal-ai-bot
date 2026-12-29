-- Suggested changes, and the log of what the user decided and what came of it. Kept for good.
create table actions (
    id uuid primary key default gen_random_uuid(),
    position bigint generated always as identity,
    owner text not null,
    doctype text not null,
    record text not null,
    decision text not null check (decision in ('approve', 'reject')),
    title text not null,
    person text not null,
    from_state text not null,
    to_state text not null,
    modified text not null,
    reason text not null,
    needs_attention boolean not null,
    status text not null default 'waiting' check (
        status in ('waiting', 'running', 'done', 'failed', 'unknown', 'dismissed', 'expired')
    ),
    result text not null default '',
    created_at timestamptz not null default now(),
    decided_at timestamptz
);
create index actions_owner on actions (owner, position desc);

-- The suggestions made in an answer, so that a reopened chat shows them again.
alter table messages add column actions uuid[] not null default '{}';

alter table actions enable row level security;
