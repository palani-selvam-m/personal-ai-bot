-- Everyone's role and who they report to. It decides whose assistant may ask whose.
create table org_chart (
    user_id uuid primary key references app_users (id) on delete cascade,
    role text not null check (role in ('ceo', 'spm', 'pm', 'tl', 'employee')),
    reports_to uuid references org_chart (user_id) on delete set null,
    changed_at timestamptz not null default now(),
    check (reports_to <> user_id)
);
create index org_chart_reports_to on org_chart (reports_to);

-- Who changed whose place, from what to what. No role after a change: taken off the chart.
create table org_changes (
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    changed_by uuid not null references app_users (id),
    user_id uuid not null references app_users (id),
    old_role text,
    old_reports_to uuid references app_users (id),
    role text,
    reports_to uuid references app_users (id)
);

alter table org_chart enable row level security;
alter table org_changes enable row level security;
