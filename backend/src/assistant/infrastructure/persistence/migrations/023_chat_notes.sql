-- What each chat was about, one row for each matter, encrypted with the user's key. They stay when
-- the chat is deleted because of its age, and go with it when the user deletes it.
create table chat_notes (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references app_users (id) on delete cascade,
    conversation_id uuid references conversations (id) on delete set null,
    title text not null,
    content text not null,
    -- 512 numbers of half the size: a sixth of what a memory takes. Empty with the free model.
    embedding halfvec(512),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create index chat_notes_newest on chat_notes (user_id, updated_at desc);
create index chat_notes_chat on chat_notes (conversation_id);

-- Chats from before this get their notes once something new is said in them, so that the first
-- start does not summarise all of them at once.
alter table conversations
    add column unnoted boolean not null default false,
    add column noted_to bigint not null default 0,  -- the last message that is in the notes
    add column note_tries smallint not null default 0,
    add column note_after timestamptz;  -- somebody is at it until then
create index conversations_unnoted on conversations (updated_at) where unnoted;

alter table chat_notes enable row level security;
grant select, insert, update, delete on chat_notes to tl_app;
create policy own on chat_notes to tl_app
    using (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid))
    with check (user_id = (select nullif(current_setting('app.user_id', true), '')::uuid));
