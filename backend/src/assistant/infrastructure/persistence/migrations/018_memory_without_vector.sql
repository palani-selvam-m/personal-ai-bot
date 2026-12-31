-- The free model makes no embeddings, and facts and playbooks can be saved with it too. They get
-- theirs once a model that makes them is used.
alter table memories drop constraint memories_check;
