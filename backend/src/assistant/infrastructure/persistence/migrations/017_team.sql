-- Questions to a whole team: the lead's step asks everyone and puts it together.
alter table chain_legs add column team boolean not null default false;
