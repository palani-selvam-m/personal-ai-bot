-- What each person lets their own bot change. What they never chose is not here.
create table bot_rules (
    user_id uuid not null references app_users (id) on delete cascade,
    connector text not null check (connector in ('erp', 'teams')),
    kind text not null check (kind in ('change', 'final')),
    choice text not null check (choice in ('off', 'ask', 'allow')),
    primary key (user_id, connector, kind)
);

-- What a bot wanted to do and its owner has to click for. The texts are encrypted with their key.
create table changes (
    id uuid primary key default gen_random_uuid(),
    position bigint generated always as identity,
    user_id uuid not null references app_users (id) on delete cascade,
    connector text not null,
    tool text not null,
    kind text not null,
    content text not null,  -- the arguments, and what the card says
    text text not null default '',
    before text not null default '',
    status text not null default 'waiting' check (
        status in ('waiting', 'running', 'done', 'failed', 'unknown', 'dismissed', 'expired')
    ),
    result text not null default '',
    created_at timestamptz not null default now(),
    decided_at timestamptz
);
create index changes_user on changes (user_id, position desc);

-- Those that came up in an answer, so that a reopened chat shows them again.
alter table messages add column changes uuid[] not null default '{}';

alter table bot_rules enable row level security;
alter table changes enable row level security;
grant select, insert, update, delete on bot_rules, changes to tl_app;
create policy own on bot_rules to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy own on changes to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
