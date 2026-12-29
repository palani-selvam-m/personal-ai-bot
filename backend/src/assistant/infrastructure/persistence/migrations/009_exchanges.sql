-- What someone was asked about through their assistant, and what it said. Only for them to read:
-- both texts are encrypted with their key, and deleted after a while.
create table exchanges (
    id uuid primary key,
    user_id uuid not null references app_users (id) on delete cascade,  -- who was asked
    requester uuid not null references app_users (id) on delete cascade,
    question text not null,
    answer text not null default '',
    note text not null default '',
    at timestamptz not null default now()
);
create index exchanges_user on exchanges (user_id, at);
alter table exchanges enable row level security;
grant select, insert, update, delete on exchanges to tl_app;
create policy own on exchanges to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));

-- Which exchange a line belongs to. The line stays when the texts are gone.
alter table access_log add column exchange uuid;
