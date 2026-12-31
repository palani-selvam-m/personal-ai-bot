-- What two servers of the app have to agree on. Neither table holds anything personal: the IDs
-- of passes between bots, and which server is working on which question just now.
create table used_passes (
    id text primary key,
    until timestamptz not null
);
create table work_turns (
    name text primary key,
    holder text not null,
    until timestamptz not null
);
alter table used_passes enable row level security;
alter table work_turns enable row level security;
