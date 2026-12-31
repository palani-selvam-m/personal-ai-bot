-- Questions being answered, only while they are. One that is still here after the app started again
-- was cut off, and its user is told. The question is encrypted with their key.
create table runs (
    id uuid primary key,  -- chosen by the page, so that a question sent twice is asked once
    user_id uuid not null references app_users (id) on delete cascade,
    conversation_id uuid,  -- of a new chat, it is saved only with the answer
    question text not null,
    created_at timestamptz not null default now()
);
create index runs_user on runs (user_id);

alter table runs enable row level security;
grant select, insert, update, delete on runs to tl_app;
create policy own on runs to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
