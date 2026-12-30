-- Requests that are checked again and again, at whatever times the user wants.
alter table jobs drop constraint jobs_kind_check;
alter table jobs add constraint jobs_kind_check
    check (kind in ('ask', 'watch', 'schedule', 'colleague', 'chain', 'poll'));

alter table jobs
    add column told text not null default '',  -- what the user knows already. Encrypted
    add column misses int not null default 0,  -- checks in a row that failed
    add column looked_at timestamptz;  -- the last check that worked
