-- Messages that several people are told, each through a card of their own.
alter table jobs drop constraint jobs_kind_check;
alter table jobs add constraint jobs_kind_check
    check (kind in ('ask', 'watch', 'schedule', 'colleague', 'chain', 'poll', 'notice'));

alter table chain_legs add column notice boolean not null default false;
alter table bot_requests add column notice boolean not null default false;
