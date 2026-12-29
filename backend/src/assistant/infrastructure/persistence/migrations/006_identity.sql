-- One person, one identity. The employee ID from the ERP says who they are; Google and Microsoft
-- accounts only open it. Everything a person has hangs on app_users.id.
alter table app_users
    alter column email drop not null,  -- only of users from before this, until the ERP confirms them
    drop column provider,
    add column employee_id text unique,
    add column erp_user text unique,
    add column name text not null default '',
    add column active boolean not null default true,
    add column confirm_again boolean not null default false,
    add column checked_at timestamptz;

create table logins (
    provider text not null,
    subject text not null,  -- the provider's own ID of the account
    email text not null,
    user_id uuid not null references app_users (id) on delete cascade,
    first_sign_in timestamptz not null default now(),
    last_sign_in timestamptz not null default now(),
    primary key (provider, subject)
);
create index logins_user on logins (user_id);
alter table logins enable row level security;

-- The one user while sign-in is off.
insert into app_users (id) values ('00000000-0000-0000-0000-000000000001');
delete from conversations where owner = 'local';

-- From here on the owner is the identity, not an email address.
insert into app_users (email)
select owner from (
    select owner from memories union select owner from conversations
    union select owner from actions union select owner from jobs
    union select owner from agents union select owner from sharing
    union select owner from bot_requests union select requester from bot_requests
    union select owner from access_log union select requester from access_log
) known
where owner <> 'local'
on conflict (email) do nothing;

create function pg_temp.person(owner text) returns uuid language sql as $$
    select case when owner = 'local' then '00000000-0000-0000-0000-000000000001'::uuid
        else (select id from public.app_users where email = owner) end
$$;

alter table memories alter column owner type uuid using pg_temp.person(owner);
alter table memories rename column owner to user_id;
alter table memories add foreign key (user_id) references app_users (id) on delete cascade;

alter table conversations alter column owner type uuid using pg_temp.person(owner);
alter table conversations rename column owner to user_id;
alter table conversations add foreign key (user_id) references app_users (id) on delete cascade;

alter table actions alter column owner type uuid using pg_temp.person(owner);
alter table actions rename column owner to user_id;
alter table actions add foreign key (user_id) references app_users (id);

alter table jobs alter column owner type uuid using pg_temp.person(owner);
alter table jobs rename column owner to user_id;
alter table jobs add foreign key (user_id) references app_users (id) on delete cascade;
alter table jobs alter column details type text using details::text;  -- it is encrypted now

alter table agents alter column owner type uuid using pg_temp.person(owner);
alter table agents rename column owner to user_id;
alter table agents add foreign key (user_id) references app_users (id) on delete cascade;

alter table sharing alter column owner type uuid using pg_temp.person(owner);
alter table sharing rename column owner to user_id;
alter table sharing add foreign key (user_id) references app_users (id) on delete cascade;

alter table bot_requests
    alter column owner type uuid using pg_temp.person(owner),
    alter column requester type uuid using pg_temp.person(requester);
alter table bot_requests
    add foreign key (owner) references app_users (id) on delete cascade,
    add foreign key (requester) references app_users (id) on delete cascade;

alter table access_log
    alter column owner type uuid using pg_temp.person(owner),
    alter column requester type uuid using pg_temp.person(requester);
alter table access_log
    add foreign key (owner) references app_users (id),
    add foreign key (requester) references app_users (id);

drop function pg_temp.person(text);

-- What the app becomes for every query on a person's own data. The tables' owner is not limited
-- by the policies below, but this role is: it gets the rows of the identity in app.user_id, and
-- none at all when that is not set. It may not touch the other tables.
do $$
begin
    create role tl_app nologin;
exception when duplicate_object then null;  -- roles belong to the whole server
end
$$;
do $$
begin
    execute format('grant tl_app to %I', current_user);
end
$$;
grant usage on schema public to tl_app;
grant select, insert, update, delete
    on memories, conversations, messages, actions, jobs, job_messages to tl_app;

create policy own on memories to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy own on conversations to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy own on actions to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
create policy own on jobs to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));

-- These belong to whoever owns the chat or job. The inner query is limited by its own policy.
create policy own on messages to tl_app
    using (conversation_id in (select id from conversations))
    with check (conversation_id in (select id from conversations));
create policy own on job_messages to tl_app
    using (job_id in (select id from jobs))
    with check (job_id in (select id from jobs));
