-- What the app did, for how long and at what cost: never what was asked, found or answered.
-- Only administrators see it, so tl_app gets no rights at all here.
create table traces (
    id text primary key,
    user_id uuid references app_users (id) on delete cascade,  -- null: a sign-in by someone unknown
    kind text not null,
    name text not null,
    cause text not null default '',  -- the trace that led to this one
    conversation_id uuid,
    started_at timestamptz not null,
    seconds double precision not null default 0,
    status text not null check (status in ('running', 'done', 'failed', 'stopped', 'interrupted')),
    error text not null default '',  -- its kind, never its text
    ai_calls int not null default 0,
    input_tokens bigint not null default 0,
    output_tokens bigint not null default 0,
    cost numeric(14, 8) not null default 0,  -- US dollars at list price
    unpriced int not null default 0  -- AI calls that are missing from the cost
);
create index traces_started on traces (started_at desc, id);
create index traces_cause on traces (cause) where cause <> '';

create table trace_steps (
    id text not null,
    trace_id text not null references traces (id) on delete cascade,
    position int not null,
    parent_id text not null default '',
    user_id uuid references app_users (id) on delete cascade,  -- whose assistant did it
    kind text not null,
    name text not null,
    started_at timestamptz not null,
    seconds double precision not null,
    status text not null,
    error text not null default '',
    provider text not null default '',
    model text not null default '',
    input_tokens int,
    output_tokens int,
    cached_tokens int,
    thinking_tokens int,
    first_words double precision,
    waited double precision not null default 0,
    cost numeric(14, 8),
    primary key (trace_id, id)
);
create index trace_steps_started on trace_steps (started_at desc);

alter table traces enable row level security;
alter table trace_steps enable row level security;

-- Work that begins later points back to the question it came from.
alter table jobs add column trace text not null default '';
alter table bot_requests add column trace text not null default '';
