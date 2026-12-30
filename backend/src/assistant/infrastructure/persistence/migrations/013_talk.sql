-- What of a question is still open, and what its owner and their assistant say about it.
-- Both are encrypted with the owner's key and go with the question. The asker never gets `talk`.
alter table bot_requests
    add column wanted text not null default '',
    add column talk text not null default '';
