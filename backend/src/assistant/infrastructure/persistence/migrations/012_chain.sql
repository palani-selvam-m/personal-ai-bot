-- A question on its way along the team chart. Each row is one step: who asks whose assistant.
-- The first row of a question has the asker on both sides, and the rest hang below it.
create table chain_legs (
    id uuid primary key,
    root uuid not null references chain_legs (id) on delete cascade,
    parent uuid references chain_legs (id) on delete cascade,
    requester uuid not null references app_users (id) on delete cascade,
    owner uuid not null references app_users (id) on delete cascade,
    about uuid[] not null default '{}',  -- people further down; empty: about the owner
    direct boolean not null default false,  -- the asker chose to skip those in between
    question text not null,  -- this and the texts below are encrypted with the owner's key
    wanted text not null default '',
    answer text not null default '',
    summary text not null default '',
    note text not null default '',
    status text not null default 'new' check (status in (
        'new', 'passed', 'waiting', 'done', 'declined', 'refused', 'not_connected', 'failed',
        'expired', 'withdrawn'
    )),
    attempts int not null default 0,
    trace text not null default '',
    created_at timestamptz not null default now(),
    expires_at timestamptz not null
);
create index chain_legs_root on chain_legs (root);
-- So that no step is made twice.
create unique index chain_legs_once on chain_legs (parent, owner, (about = '{}'));
alter table chain_legs enable row level security;

-- `requester` is one step away. `origin` is who began it, when that is someone else.
alter table bot_requests
    add column leg uuid references chain_legs (id) on delete set null,
    add column origin uuid references app_users (id) on delete cascade;
alter table exchanges add column origin uuid references app_users (id) on delete cascade;
alter table access_log add column origin uuid references app_users (id) on delete cascade;

alter table jobs drop constraint jobs_kind_check;
alter table jobs add constraint jobs_kind_check
    check (kind in ('ask', 'watch', 'schedule', 'colleague', 'chain'));
