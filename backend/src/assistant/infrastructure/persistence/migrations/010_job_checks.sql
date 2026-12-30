-- When a running job was last looked at, and when it will be again. Times only, for the page.
alter table jobs
    add column checked_at timestamptz,
    add column next_at timestamptz;
