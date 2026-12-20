-- Run this SQL once in your Supabase Project -> SQL Editor
-- Creates all 5 offline-syncable tables for Khata Android App

create table if not exists public.accounts (
  id text primary key,
  name text not null,
  type text not null default 'cash',
  account_number text default '',
  opening_balance double precision not null default 0,
  is_active boolean not null default true,
  is_deleted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.categories (
  id text primary key,
  name text not null,
  type text not null,
  is_active boolean not null default true,
  is_deleted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.contacts (
  id text primary key,
  name text not null,
  phone text default '',
  whatsapp_number text default '',
  address text default '',
  notes text default '',
  opening_balance double precision not null default 0,
  opening_type text not null default 'TO_GET',
  is_active boolean not null default true,
  is_deleted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.transactions (
  id text primary key,
  date text not null,
  type text not null,
  amount double precision not null,
  account_id text not null references public.accounts(id),
  to_account_id text references public.accounts(id),
  category_id text references public.categories(id),
  description text default '',
  ledger_tag text not null default 'personal',
  is_deleted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.khata_entries (
  id text primary key,
  contact_id text not null references public.contacts(id),
  date text not null,
  due_date text,
  entry_type text not null,
  amount double precision not null,
  account_id text references public.accounts(id),
  reference_no text default '',
  description text default '',
  is_deleted boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Enable Row Level Security with open policy for your personal app key
-- (For multi-user production, restrict by auth.uid())
alter table public.accounts enable row level security;
alter table public.categories enable row level security;
alter table public.contacts enable row level security;
alter table public.transactions enable row level security;
alter table public.khata_entries enable row level security;

create policy "Allow all for anon/authenticated" on public.accounts for all using (true) with check (true);
create policy "Allow all for anon/authenticated" on public.categories for all using (true) with check (true);
create policy "Allow all for anon/authenticated" on public.contacts for all using (true) with check (true);
create policy "Allow all for anon/authenticated" on public.transactions for all using (true) with check (true);
create policy "Allow all for anon/authenticated" on public.khata_entries for all using (true) with check (true);
