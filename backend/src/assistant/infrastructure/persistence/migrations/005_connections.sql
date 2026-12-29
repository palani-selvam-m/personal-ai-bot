-- Who signs in, and what each of them connected. Other ways to sign in can point to the same id.
create table app_users (
    id uuid primary key default gen_random_uuid(),
    email text not null unique,
    provider text not null default '',
    first_sign_in timestamptz not null default now(),
    last_sign_in timestamptz not null default now(),
    setup_done boolean not null default false
);

-- `value` is encrypted before it is sent here. The key is never in the database.
create table connections (
    user_id uuid not null references app_users (id) on delete cascade,
    name text not null,
    value text not null,
    updated_at timestamptz not null default now(),
    primary key (user_id, name)
);

-- The same for what everyone shares, such as the ERP address, and for the single user while
-- sign-in is off.
create table app_connections (
    name text primary key,
    value text not null,
    updated_at timestamptz not null default now()
);

alter table app_users enable row level security;
alter table connections enable row level security;
alter table app_connections enable row level security;
