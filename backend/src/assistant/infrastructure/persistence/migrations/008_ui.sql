-- A memory can be switched off without losing it. Where it came from is empty for older ones.
alter table memories
    add column active boolean not null default true,
    add column origin text not null default '' check (origin in ('', 'chat', 'page'));

-- The records an answer was made from: a list as JSON, encrypted like the answer itself.
alter table messages add column sources text not null default '';
