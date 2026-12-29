-- Work that goes on after the answer: asking people, watching a record, repeating a question.
create table jobs (
    id uuid primary key default gen_random_uuid(),
    position bigint generated always as identity,
    owner text not null,
    conversation_id uuid,  -- where the result goes; that chat may have been deleted since
    kind text not null check (kind in ('ask', 'watch', 'schedule')),
    title text not null,
    details jsonb not null,
    status text not null default 'waiting' check (
        status in ('waiting', 'running', 'done', 'failed', 'cancelled', 'dismissed', 'expired')
    ),
    progress text not null default '',
    result text not null default '',
    unseen boolean not null default false,
    created_at timestamptz not null default now(),
    decided_at timestamptz,
    finished_at timestamptz
);
create index jobs_owner on jobs (owner, position desc);

-- Everything sent for a job and everything received in reply. Kept, as the log of what was sent.
create table job_messages (
    id bigint generated always as identity primary key,
    job_id uuid not null references jobs on delete cascade,
    chat_id text not null,
    person text not null,
    step int not null default 0,  -- 0 is the question, 1 and up the reminders
    text text not null,
    state text not null check (state in ('sending', 'sent', 'failed', 'unknown', 'received')),
    note text not null default '',
    received_id text,  -- the ID in Teams, of replies only
    at timestamptz not null
);
-- These two are what keeps a message from being sent, or a reply from being kept, twice.
create unique index job_messages_sent on job_messages (job_id, chat_id, step)
    where state <> 'received';
create unique index job_messages_received on job_messages (job_id, chat_id, received_id)
    where state = 'received';

alter table messages add column jobs uuid[] not null default '{}';

alter table jobs enable row level security;
alter table job_messages enable row level security;
