-- What happened to a question on its way: received, looked, passed on, answered, sent back.
-- Encrypted with the key of the person each row belongs to, like the texts next to it.
alter table chain_legs add column trail text not null default '';
alter table exchanges add column steps text not null default '';
alter table jobs add column steps text not null default '';
