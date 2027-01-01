-- What a user thought of an answer: a thumb, and the record of how the answer was made. The question
-- and the answer are only copied here if the user says so, encrypted with their key like the chat.
create table ratings (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references app_users (id) on delete cascade,
    trace text not null,  -- of the question, see `traces`
    conversation_id uuid,  -- goes with the chat when the user deletes it
    rating text not null check (rating in ('up', 'down')),
    tools text[] not null default '{}',
    allowed boolean not null default false,  -- to be used as an example
    question text not null default '',
    answer text not null default '',
    note text not null default '',  -- what was wrong, in the user's words
    created_at timestamptz not null default now(),
    unique (user_id, trace)
);
create index ratings_newest on ratings (created_at desc);
create index ratings_trace on ratings (trace);

alter table messages add column trace text not null default '';

alter table ratings enable row level security;
grant select, insert, update, delete on ratings to tl_app;
create policy own on ratings to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
