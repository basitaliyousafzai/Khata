/**
 * Supabase Two-Way Offline-First Sync Engine.
 * - Reads Supabase Project URL + Anon/Secret Key from local IndexedDB `meta`.
 * - Pushes all local records with `sync_status === 'pending'` via upsert.
 * - Pulls remote records updated since `last_sync_at` and merges using last-write-wins.
 */
import { createClient } from '@supabase/supabase-js';
import { TABLES, getDb, getMeta, nowIso, setMeta } from './localDb.js';

const DEFAULT_SUPABASE_URL = 'https://cbkkhiqdevczditbyihm.supabase.co';
const DEFAULT_SUPABASE_KEY = 'sb_publishable_0iJYyBGKgHtEKIynmkFdPg_XWgs3EIX';

let _client = null;
let _clientKey = '';

export async function getSupabaseCredentials() {
  const url = (await getMeta('supabase_url', DEFAULT_SUPABASE_URL)) || DEFAULT_SUPABASE_URL;
  const key = (await getMeta('supabase_key', DEFAULT_SUPABASE_KEY)) || DEFAULT_SUPABASE_KEY;
  return { url: url.trim(), key: key.trim() };
}

export async function saveSupabaseCredentials(url, key) {
  await setMeta('supabase_url', (url || '').trim());
  await setMeta('supabase_key', (key || '').trim());
  _client = null;
  _clientKey = '';
}

export async function getSupabaseClient() {
  const { url, key } = await getSupabaseCredentials();
  if (!url || !key) return null;
  const sig = `${url}|${key}`;
  if (!_client || _clientKey !== sig) {
    _client = createClient(url, key, {
      auth: { persistSession: false, autoRefreshToken: false },
    });
    _clientKey = sig;
  }
  return _client;
}

export async function testSupabaseConnection(url, key) {
  const client = createClient(url.trim(), key.trim(), {
    auth: { persistSession: false, autoRefreshToken: false },
  });
  const { error } = await client.from('accounts').select('id').limit(1);
  if (error) throw new Error(error.message);
  return true;
}

function stripLocalFields(row) {
  const copy = { ...row };
  delete copy.sync_status;
  return copy;
}

export async function syncWithSupabase() {
  if (!navigator.onLine) {
    return { ok: false, offline: true, message: 'Device is offline. Changes saved locally.' };
  }
  const client = await getSupabaseClient();
  if (!client) {
    return { ok: false, unconfigured: true, message: 'Supabase URL & Key not configured yet.' };
  }

  const db = await getDb();
  const lastSync = await getMeta('last_sync_at', '1970-01-01T00:00:00.000Z');
  let pushed = 0;
  let pulled = 0;

  // 1. Push pending local records to Supabase (in dependency order)
  for (const table of TABLES) {
    const pending = await db.getAllFromIndex(table, 'sync_status', 'pending');
    if (pending.length > 0) {
      const payload = pending.map(stripLocalFields);
      const { error } = await client.from(table).upsert(payload, { onConflict: 'id' });
      if (error) {
        throw new Error(`Push ${table} failed: ${error.message}`);
      }
      const tx = db.transaction(table, 'readwrite');
      for (const row of pending) {
        await tx.store.put({ ...row, sync_status: 'synced' });
      }
      await tx.done;
      pushed += pending.length;
    }
  }

  // 2. Pull remote changes updated since lastSync
  const syncStartedAt = nowIso();
  for (const table of TABLES) {
    const { data, error } = await client
      .from(table)
      .select('*')
      .gte('updated_at', lastSync)
      .order('updated_at', { ascending: true });

    if (error) {
      throw new Error(`Pull ${table} failed: ${error.message}`);
    }
    if (data && data.length > 0) {
      const tx = db.transaction(table, 'readwrite');
      for (const remoteRow of data) {
        const localRow = await tx.store.get(remoteRow.id);
        const remoteTime = new Date(remoteRow.updated_at || 0).getTime();
        const localTime = localRow ? new Date(localRow.updated_at || 0).getTime() : 0;

        // Last-write-wins: only overwrite if remote is newer or local doesn't exist
        if (!localRow || remoteTime >= localTime) {
          await tx.store.put({ ...remoteRow, sync_status: 'synced' });
          pulled += 1;
        }
      }
      await tx.done;
    }
  }

  await setMeta('last_sync_at', syncStartedAt);
  return {
    ok: true,
    pushed,
    pulled,
    last_sync_at: syncStartedAt,
    message: `Synced! Pushed ${pushed}, pulled ${pulled} record(s).`,
  };
}
