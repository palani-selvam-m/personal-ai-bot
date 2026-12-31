-- New messages in the mail and chats of a user, for 30 days. What they say and who sent them is
-- encrypted with that user's key.
create table arrivals (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references app_users (id) on delete cascade,
    channel text not null,
    external_id text not null,  -- each message is told once, however often we hear of it
    kind text not null,
    content text not null,
    at timestamptz not null,
    seen_at timestamptz,
    created_at timestamptz not null default now(),
    unique (user_id, channel, external_id)
);
create index arrivals_newest on arrivals (user_id, at desc);

-- How the app hears of them, for each account. `lookup` leads from a notification to its user; for
-- mail it is made from the address with the app's key, so that no address can be read here.
create table watches (
    user_id uuid not null references app_users (id) on delete cascade,
    channel text not null,
    active boolean not null default true,
    cursor text not null default '',
    lookup text not null default '',
    details text not null default '',
    problem text not null default '',
    renewed_at timestamptz,
    next_at timestamptz not null default now(),  -- when to look without being told
    primary key (user_id, channel)
);
create index watches_lookup on watches (channel, lookup);

alter table arrivals enable row level security;
alter table watches enable row level security;
grant select, insert, update, delete on arrivals, watches to tl_app;
create policy own on arrivals to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy own on watches to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
