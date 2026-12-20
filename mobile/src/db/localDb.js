/**
 * Offline-First Local Database (IndexedDB via `idb`).
 * Every write happens locally first with `sync_status: 'pending'` and `updated_at`.
 * Works 100% offline with zero network dependency.
 */
import { openDB } from 'idb';

const DB_NAME = 'khata_offline_db';
const DB_VERSION = 1;

export const TABLES = ['accounts', 'categories', 'contacts', 'transactions', 'khata_entries'];

let _dbPromise = null;

export function getDb() {
  if (!_dbPromise) {
    _dbPromise = openDB(DB_NAME, DB_VERSION, {
      upgrade(db) {
        for (const t of TABLES) {
          if (!db.objectStoreNames.contains(t)) {
            const store = db.createObjectStore(t, { keyPath: 'id' });
            store.createIndex('sync_status', 'sync_status');
            store.createIndex('updated_at', 'updated_at');
          }
        }
        if (!db.objectStoreNames.contains('meta')) {
          db.createObjectStore('meta', { keyPath: 'key' });
        }
      },
    });
  }
  return _dbPromise;
}

export function newId() {
  if (crypto && crypto.randomUUID) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function nowIso() {
  return new Date().toISOString();
}

export function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export async function getMeta(key, fallback = null) {
  const db = await getDb();
  const row = await db.get('meta', key);
  return row ? row.value : fallback;
}

export async function setMeta(key, value) {
  const db = await getDb();
  await db.put('meta', { key, value });
}

export async function getAll(table, includeDeleted = false) {
  const db = await getDb();
  const rows = await db.getAll(table);
  if (includeDeleted) return rows;
  return rows.filter((r) => !r.is_deleted);
}

export async function getById(table, id) {
  const db = await getDb();
  return db.get(table, id);
}

export async function saveRecord(table, record) {
  const db = await getDb();
  const now = nowIso();
  const item = {
    ...record,
    id: record.id || newId(),
    is_deleted: Boolean(record.is_deleted),
    created_at: record.created_at || now,
    updated_at: now,
    sync_status: 'pending',
  };
  await db.put(table, item);
  return item;
}

export async function softDeleteRecord(table, id) {
  const db = await getDb();
  const existing = await db.get(table, id);
  if (!existing) return null;
  const updated = {
    ...existing,
    is_deleted: true,
    updated_at: nowIso(),
    sync_status: 'pending',
  };
  await db.put(table, updated);
  return updated;
}

export async function getPendingCount() {
  const db = await getDb();
  let count = 0;
  for (const t of TABLES) {
    const pending = await db.getAllFromIndex(t, 'sync_status', 'pending');
    count += pending.length;
  }
  return count;
}

export async function seedDefaultsIfEmpty() {
  const accounts = await getAll('accounts', true);
  if (accounts.length === 0) {
    const defaults = [
      { id: 'acc-cash', name: 'Cash', type: 'cash', opening_balance: 0, is_active: true },
      { id: 'acc-bank', name: 'Bank', type: 'bank', opening_balance: 0, is_active: true },
      { id: 'acc-jazzcash', name: 'JazzCash', type: 'wallet', opening_balance: 0, is_active: true },
      { id: 'acc-easypaisa', name: 'Easypaisa', type: 'wallet', opening_balance: 0, is_active: true },
    ];
    for (const a of defaults) {
      await saveRecord('accounts', a);
    }
  }

  const cats = await getAll('categories', true);
  if (cats.length === 0) {
    const exp = ['Food', 'Rent', 'Utilities', 'Transport', 'Fuel', 'Mobile/Internet', 'Medical', 'Education', 'Shopping', 'Family', 'Other'];
    const inc = ['Salary', 'Business', 'Sale', 'Gift', 'Refund', 'Other'];
    for (const name of exp) {
      await saveRecord('categories', { id: `cat-exp-${name.toLowerCase().replace(/[^a-z0-9]/g, '')}`, name, type: 'expense', is_active: true });
    }
    for (const name of inc) {
      await saveRecord('categories', { id: `cat-inc-${name.toLowerCase().replace(/[^a-z0-9]/g, '')}`, name, type: 'income', is_active: true });
    }
  }
}

export async function exportAllJson() {
  const out = {};
  for (const t of TABLES) {
    out[t] = await getAll(t, true);
  }
  return out;
}

export async function restoreAllJson(data) {
  if (!data || typeof data !== 'object') {
    throw new Error('Invalid backup file format.');
  }
  const db = await getDb();
  let restoredCount = 0;
  for (const t of TABLES) {
    const rows = Array.isArray(data[t]) ? data[t] : [];
    const tx = db.transaction(t, 'readwrite');
    await tx.store.clear();
    for (const row of rows) {
      if (row && row.id) {
        await tx.store.put({ ...row, sync_status: 'pending' });
        restoredCount += 1;
      }
    }
    await tx.done;
  }
  return restoredCount;
}
