import {
  exportAllJson,
  getMeta,
  getPendingCount,
  restoreAllJson,
  saveRecord,
  seedDefaultsIfEmpty,
  setMeta,
  softDeleteRecord,
  todayIso,
} from './db/localDb.js';
import {
  buildPersonLedger,
  buildWhatsAppUrl,
  computeDashboardState,
  formatDate,
  formatMoney,
} from './db/ledger.js';
import {
  getSupabaseCredentials,
  saveSupabaseCredentials,
  syncWithSupabase,
  testSupabaseConnection,
} from './db/supabaseSync.js';

const state = {
  tab: 'home', // home | daily | khata | person | reports | settings
  selectedContactId: null,
  online: navigator.onLine,
  pendingCount: 0,
  lastSync: '',
  syncing: false,
  toast: null,
  dash: {
    accounts: [],
    categories: [],
    contacts: [],
    transactions: [],
    khataEntries: [],
    totalBalance: 0,
    totalToGet: 0,
    totalToGive: 0,
    netWorth: 0,
  },
  supaUrl: '',
  supaKey: '',
  khataFilter: 'all',
  khataSearch: '',
  txType: 'expense',
  modal: null, // 'add_person' | 'add_khata' | null
  modalEntryType: 'GIVEN',
};

function showToast(msg, type = 'success') {
  state.toast = { msg, type };
  render();
  setTimeout(() => {
    state.toast = null;
    render();
  }, 3500);
}

async function refreshData() {
  await seedDefaultsIfEmpty();
  state.dash = await computeDashboardState();
  state.pendingCount = await getPendingCount();
  state.lastSync = (await getMeta('last_sync_at', '')) || '';
  const creds = await getSupabaseCredentials();
  state.supaUrl = creds.url;
  state.supaKey = creds.key;
  render();
}

async function triggerSync(silent = false) {
  if (state.syncing) return;
  state.syncing = true;
  render();
  try {
    const res = await syncWithSupabase();
    if (!silent || res.ok) {
      showToast(res.message, res.ok ? 'success' : res.offline ? 'warning' : 'info');
    }
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
  } catch (e) {
    showToast(e.message, 'error');
  } finally {
    state.syncing = false;
    render();
  }
}

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function renderHeader() {
  const badgeColor = state.online ? 'bg-emerald-500/20 text-emerald-100' : 'bg-amber-500/30 text-amber-100';
  return `
    <header class="sticky top-0 z-30 bg-brand-700 text-white px-4 py-3 shadow-md flex items-center justify-between">
      <div class="flex items-center gap-2.5">
        <div class="w-8 h-8 rounded-xl bg-white/15 flex items-center justify-center font-bold text-lg">ک</div>
        <div>
          <div class="font-bold text-base leading-tight">Khata Mobile</div>
          <div class="text-[11px] text-teal-100 flex items-center gap-1.5">
            <span class="px-1.5 py-0.5 rounded ${badgeColor}">${state.online ? '● Online' : '● Offline'}</span>
            ${state.pendingCount > 0 ? `<span class="px-1.5 py-0.5 rounded bg-amber-400/25">${state.pendingCount} pending</span>` : '<span>All synced</span>'}
          </div>
        </div>
      </div>
      <button id="btnSyncNow" class="px-3 py-1.5 rounded-xl bg-white/15 hover:bg-white/25 text-xs font-semibold">
        ${state.syncing ? 'Syncing...' : '↻ Sync'}
      </button>
    </header>
  `;
}

function renderHome() {
  const d = state.dash;
  const recentTx = d.transactions.slice(0, 6);
  return `
    <div class="space-y-4">
      <div class="grid grid-cols-2 gap-2.5">
        <button data-quick-tx="expense" class="py-3 rounded-2xl bg-rose-600 text-white font-semibold text-sm shadow-sm">+ Expense</button>
        <button data-quick-tx="income" class="py-3 rounded-2xl bg-emerald-600 text-white font-semibold text-sm shadow-sm">+ Income</button>
        <button data-quick-khata="GIVEN" class="py-2.5 rounded-2xl bg-orange-600 text-white font-semibold text-sm shadow-sm">+ I Gave</button>
        <button data-quick-khata="RECEIVED" class="py-2.5 rounded-2xl bg-teal-700 text-white font-semibold text-sm shadow-sm">+ I Received</button>
      </div>

      <div class="grid grid-cols-2 gap-3">
        <div class="bg-white dark:bg-slate-900 rounded-2xl p-3.5 border border-slate-200 dark:border-slate-800">
          <div class="text-[11px] text-slate-500">Total Accounts</div>
          <div class="text-lg font-bold mt-0.5">${formatMoney(d.totalBalance)}</div>
          <div class="text-[11px] text-slate-400">Net worth: ${formatMoney(d.netWorth)}</div>
        </div>
        <div class="bg-white dark:bg-slate-900 rounded-2xl p-3.5 border border-slate-200 dark:border-slate-800">
          <div class="text-[11px] text-emerald-700">You Will GET</div>
          <div class="text-base font-bold text-emerald-600">${formatMoney(d.totalToGet)}</div>
          <div class="text-[11px] text-rose-700 mt-1">You Will GIVE</div>
          <div class="text-sm font-bold text-rose-600">${formatMoney(d.totalToGive)}</div>
        </div>
      </div>

      <div class="grid grid-cols-2 gap-2.5">
        ${d.accounts.map((a) => `
          <div class="bg-white dark:bg-slate-900 rounded-2xl p-3 border border-slate-200 dark:border-slate-800">
            <div class="text-[10px] uppercase text-slate-400 font-semibold">${esc(a.type)}</div>
            <div class="font-bold text-sm truncate">${esc(a.name)}</div>
            <div class="text-sm font-extrabold mt-0.5 ${a.balance < 0 ? 'text-rose-600' : 'text-teal-700 dark:text-teal-400'}">${formatMoney(a.balance)}</div>
          </div>
        `).join('')}
      </div>

      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
        <div class="flex justify-between items-center mb-2">
          <h3 class="font-bold text-sm">Recent Transactions</h3>
          <button data-nav="daily" class="text-xs text-brand-700 font-semibold">View all →</button>
        </div>
        <div class="divide-y divide-slate-100 dark:divide-slate-800 text-sm">
          ${recentTx.length ? recentTx.map((t) => {
            const cat = d.categories.find((c) => c.id === t.category_id);
            const acc = d.accounts.find((a) => a.id === t.account_id);
            return `
              <div class="py-2 flex justify-between items-center gap-2">
                <div class="min-w-0">
                  <div class="font-medium truncate">${esc(t.type === 'transfer' ? 'Transfer' : (cat?.name || t.type))}</div>
                  <div class="text-xs text-slate-400 truncate">${formatDate(t.date)} • ${esc(acc?.name || '')} ${t.description ? '• ' + esc(t.description) : ''}</div>
                </div>
                <div class="font-bold shrink-0 ${t.type === 'income' ? 'text-emerald-600' : t.type === 'expense' ? 'text-rose-600' : 'text-sky-600'}">
                  ${t.type === 'income' ? '+' : t.type === 'expense' ? '-' : '⇄'} ${formatMoney(t.amount)}
                </div>
              </div>
            `;
          }).join('') : '<div class="py-4 text-center text-xs text-slate-400">No transactions yet. Works 100% offline!</div>'}
        </div>
      </div>
    </div>
  `;
}

function renderDaily() {
  const d = state.dash;
  const cats = d.categories.filter((c) => c.type === state.txType);
  return `
    <div class="space-y-4">
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
        <div class="flex gap-2">
          ${['expense', 'income', 'transfer'].map((t) => `
            <button data-set-txtype="${t}" class="flex-1 py-2 rounded-xl text-xs font-bold capitalize ${state.txType === t ? (t === 'expense' ? 'bg-rose-600 text-white' : t === 'income' ? 'bg-emerald-600 text-white' : 'bg-sky-600 text-white') : 'bg-slate-100 dark:bg-slate-800'}">${t}</button>
          `).join('')}
        </div>
        <form id="txForm" class="space-y-2.5">
          <div class="grid grid-cols-2 gap-2.5">
            <input type="date" name="date" value="${todayIso()}" required class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm" />
            <input type="number" step="0.01" min="0.01" name="amount" placeholder="Amount (Rs.)" required class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-bold" />
          </div>
          <div class="grid grid-cols-2 gap-2.5">
            <select name="account_id" required class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
              ${d.accounts.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}
            </select>
            ${state.txType === 'transfer' ? `
              <select name="to_account_id" required class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                ${d.accounts.map((a) => `<option value="${a.id}">To: ${esc(a.name)}</option>`).join('')}
              </select>
            ` : `
              <select name="category_id" class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                ${cats.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}
              </select>
            `}
          </div>
          <input type="text" name="description" placeholder="Note / description" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm urdu-text" />
          <button type="submit" class="w-full py-2.5 rounded-xl bg-brand-700 text-white font-semibold text-sm">Save Offline & Queue Sync</button>
        </form>
      </div>

      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800">
        ${d.transactions.length ? d.transactions.map((t) => {
          const cat = d.categories.find((c) => c.id === t.category_id);
          const acc = d.accounts.find((a) => a.id === t.account_id);
          return `
            <div class="p-3 flex items-center justify-between gap-2 text-sm">
              <div class="min-w-0">
                <div class="font-semibold truncate">${esc(t.type === 'transfer' ? 'Transfer' : (cat?.name || t.type))}</div>
                <div class="text-xs text-slate-400 truncate">${formatDate(t.date)} • ${esc(acc?.name || '')} ${t.description ? '• ' + esc(t.description) : ''}</div>
              </div>
              <div class="flex items-center gap-2 shrink-0">
                <span class="font-bold ${t.type === 'income' ? 'text-emerald-600' : t.type === 'expense' ? 'text-rose-600' : 'text-sky-600'}">${formatMoney(t.amount)}</span>
                <button data-del-tx="${t.id}" class="p-1 text-xs text-rose-500">🗑️</button>
              </div>
            </div>
          `;
        }).join('') : '<div class="p-8 text-center text-xs text-slate-400">No transactions yet.</div>'}
      </div>
    </div>
  `;
}

function renderKhata() {
  const d = state.dash;
  let list = d.contacts;
  if (state.khataSearch) {
    const q = state.khataSearch.toLowerCase();
    list = list.filter((p) => p.name.toLowerCase().includes(q) || (p.phone || '').includes(q));
  }
  if (state.khataFilter !== 'all') {
    list = list.filter((p) => p.status.toLowerCase() === state.khataFilter);
  }
  return `
    <div class="space-y-3">
      <div class="flex gap-2">
        <input id="khataSearchInput" type="text" value="${esc(state.khataSearch)}" placeholder="Search person or phone..." class="flex-1 px-3.5 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm" />
        <button id="btnOpenAddPerson" class="px-4 py-2 rounded-xl bg-brand-700 text-white text-sm font-semibold">+ Person</button>
      </div>
      <div class="flex gap-1.5 overflow-x-auto pb-1">
        ${['all', 'to_get', 'to_give', 'settled'].map((f) => `
          <button data-khata-filter="${f}" class="px-3 py-1 rounded-xl text-xs font-semibold capitalize whitespace-nowrap ${state.khataFilter === f ? 'bg-brand-700 text-white' : 'bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800'}">${f.replace('_', ' ')}</button>
        `).join('')}
      </div>
      <div class="space-y-2">
        ${list.length ? list.map((p) => `
          <div data-open-person="${p.id}" class="bg-white dark:bg-slate-900 rounded-2xl p-3.5 border border-slate-200 dark:border-slate-800 flex items-center justify-between cursor-pointer">
            <div class="min-w-0">
              <div class="font-bold urdu-text truncate">${esc(p.name)}</div>
              <div class="text-xs text-slate-400">${esc(p.phone || 'No phone')}</div>
            </div>
            <div class="text-right shrink-0">
              <div class="font-bold ${p.status === 'TO_GET' ? 'text-emerald-600' : p.status === 'TO_GIVE' ? 'text-rose-600' : 'text-slate-400'}">${formatMoney(p.abs_balance)}</div>
              <div class="text-[10px] font-semibold ${p.status === 'TO_GET' ? 'text-emerald-600' : p.status === 'TO_GIVE' ? 'text-rose-600' : 'text-slate-400'}">${p.status === 'TO_GET' ? 'You GET' : p.status === 'TO_GIVE' ? 'You GIVE' : 'Settled'}</div>
            </div>
          </div>
        `).join('') : '<div class="bg-white dark:bg-slate-900 rounded-2xl p-8 text-center text-xs text-slate-400">No people yet. Tap <strong>+ Person</strong> to add one.</div>'}
      </div>
    </div>
  `;
}

function renderPersonDetail() {
  const d = state.dash;
  const contact = d.contacts.find((c) => c.id === state.selectedContactId);
  if (!contact) {
    state.tab = 'khata';
    return renderKhata();
  }
  const accMap = Object.fromEntries(d.accounts.map((a) => [a.id, a]));
  const entries = d.khataEntries.filter((e) => e.contact_id === contact.id);
  const led = buildPersonLedger(contact, entries, accMap);
  const waMsg = `Assalam o Alaikum ${contact.name}, your Khata balance as of ${formatDate(todayIso())} is ${formatMoney(Math.abs(led.closingBalance))} (${led.closingBalance >= 0 ? 'receivable' : 'payable'}). Thank you.`;
  const waUrl = buildWhatsAppUrl(contact.whatsapp_number || contact.phone, waMsg);

  return `
    <div class="space-y-3">
      <button data-nav="khata" class="text-xs text-slate-500 font-semibold">← Back to People</button>
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
          <div class="flex justify-between items-start gap-2">
          <div>
            <h2 class="text-xl font-bold urdu-text">${esc(contact.name)}</h2>
            <div class="text-xs text-slate-500">${esc(contact.phone || '')}</div>
            <div class="mt-1.5 flex gap-2">
              <button id="btnEditPerson" class="px-2 py-0.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-[11px] font-semibold">✏️ Edit</button>
              <button id="btnDelPerson" class="px-2 py-0.5 rounded-lg bg-rose-50 text-rose-600 text-[11px] font-semibold">🗑️ Delete</button>
            </div>
          </div>
          <div class="text-right">
            <div class="text-xl font-extrabold ${led.closingBalance > 0 ? 'text-emerald-600' : led.closingBalance < 0 ? 'text-rose-600' : 'text-slate-400'}">${formatMoney(Math.abs(led.closingBalance))}</div>
            <div class="text-xs font-bold">${led.closingBalance > 0 ? 'You will GET (Dr)' : led.closingBalance < 0 ? 'You will GIVE (Cr)' : 'Settled'}</div>
          </div>
        </div>
        <div class="grid grid-cols-3 gap-2 mt-3 pt-3 border-t border-slate-100 dark:border-slate-800">
          <button data-person-entry="GIVEN" class="py-2 rounded-xl bg-orange-600 text-white text-xs font-bold">I Gave</button>
          <button data-person-entry="RECEIVED" class="py-2 rounded-xl bg-emerald-600 text-white text-xs font-bold">I Received</button>
          <button data-person-entry="TAKEN" class="py-2 rounded-xl bg-indigo-600 text-white text-xs font-bold">I Took</button>
          <button data-person-entry="PAID" class="py-2 rounded-xl bg-slate-700 text-white text-xs font-bold">I Paid</button>
          <button data-person-entry="ADJUSTMENT_MINUS" class="py-2 rounded-xl bg-amber-500 text-white text-xs font-bold">Adjust</button>
          <a href="${waUrl}" target="_blank" rel="noopener" class="py-2 rounded-xl bg-green-600 text-white text-xs font-bold text-center">WhatsApp</a>
        </div>
      </div>

      <div class="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 overflow-x-auto">
        <table class="w-full text-xs text-left">
          <thead class="bg-brand-700 text-white">
            <tr><th class="px-2.5 py-2">Date</th><th class="px-2.5 py-2">Particulars</th><th class="px-2.5 py-2 text-right">Dr</th><th class="px-2.5 py-2 text-right">Cr</th><th class="px-2.5 py-2 text-right">Bal</th><th class="px-2.5 py-2"></th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100 dark:divide-slate-800">
            ${led.rows.map((r) => `
              <tr class="${r.is_opening ? 'bg-slate-50 dark:bg-slate-800/40 font-semibold' : ''}">
                <td class="px-2.5 py-2 whitespace-nowrap">${r.date ? formatDate(r.date) : '-'}</td>
                <td class="px-2.5 py-2 urdu-text">${esc(r.particulars)}</td>
                <td class="px-2.5 py-2 text-right text-orange-600">${r.debit ? r.debit.toLocaleString() : ''}</td>
                <td class="px-2.5 py-2 text-right text-emerald-600">${r.credit ? r.credit.toLocaleString() : ''}</td>
                <td class="px-2.5 py-2 text-right font-bold whitespace-nowrap">${esc(r.running_label)}</td>
                <td class="px-2 py-2 text-right">${!r.is_opening ? `<button data-del-ke="${r.id}" class="text-rose-500 text-xs">🗑️</button>` : ''}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderReports() {
  const d = state.dash;
  const toGet = d.contacts.filter((c) => c.status === 'TO_GET');
  const toGive = d.contacts.filter((c) => c.status === 'TO_GIVE');
  return `
    <div class="space-y-4">
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
        <h3 class="font-bold text-sm text-emerald-700 mb-2">Receivables (Who Owes Me) — ${formatMoney(d.totalToGet)}</h3>
        <div class="divide-y divide-slate-100 dark:divide-slate-800 text-sm">
          ${toGet.length ? toGet.map((p) => `<div class="py-2 flex justify-between"><span class="urdu-text">${esc(p.name)}</span><strong class="text-emerald-600">${formatMoney(p.abs_balance)}</strong></div>`).join('') : '<div class="text-xs text-slate-400 py-2">None</div>'}
        </div>
      </div>
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800">
        <h3 class="font-bold text-sm text-rose-700 mb-2">Payables (Whom I Owe) — ${formatMoney(d.totalToGive)}</h3>
        <div class="divide-y divide-slate-100 dark:divide-slate-800 text-sm">
          ${toGive.length ? toGive.map((p) => `<div class="py-2 flex justify-between"><span class="urdu-text">${esc(p.name)}</span><strong class="text-rose-600">${formatMoney(p.abs_balance)}</strong></div>`).join('') : '<div class="text-xs text-slate-400 py-2">None</div>'}
        </div>
      </div>
    </div>
  `;
}

function renderSettings() {
  return `
    <div class="space-y-4">
      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
        <h3 class="font-bold text-base">☁️ Online Database Sync (Supabase)</h3>
        <p class="text-xs text-slate-500">Enter your Supabase Project URL and Anon/Secret Key. The app works 100% offline and syncs automatically when online.</p>
        <form id="supaForm" class="space-y-2.5">
          <div>
            <label class="text-xs text-slate-500">Supabase Project URL</label>
            <input type="url" name="url" value="${esc(state.supaUrl)}" placeholder="https://xyzcompany.supabase.co" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-mono" />
          </div>
          <div>
            <label class="text-xs text-slate-500">Supabase Anon / Secret Key</label>
            <input type="password" name="key" value="${esc(state.supaKey)}" placeholder="eyJhbGciOi..." class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-mono" />
          </div>
          <div class="flex gap-2">
            <button type="submit" class="flex-1 py-2.5 rounded-xl bg-brand-700 text-white text-sm font-semibold">Save Credentials</button>
            <button type="button" id="btnTestSupa" class="px-4 py-2.5 rounded-xl bg-slate-100 dark:bg-slate-800 text-sm font-semibold">Test</button>
          </div>
        </form>
        <div class="text-xs text-slate-500 pt-1">
          Last synced: <strong>${state.lastSync ? new Date(state.lastSync).toLocaleString() : 'Never'}</strong> • Pending changes: <strong>${state.pendingCount}</strong>
        </div>
      </div>

      <div class="bg-white dark:bg-slate-900 rounded-2xl p-4 border border-slate-200 dark:border-slate-800 space-y-3">
        <h3 class="font-bold text-base">💾 Backup & Restore (Offline)</h3>
        <p class="text-xs text-slate-500">Save a backup file to your phone or restore from a previous JSON backup.</p>
        <div class="flex flex-wrap gap-2">
          <button id="btnExportJson" class="flex-1 py-2.5 rounded-xl bg-emerald-600 text-white text-xs font-semibold">⬇ Export Backup (JSON)</button>
          <label class="flex-1 py-2.5 rounded-xl bg-amber-600 text-white text-xs font-semibold text-center cursor-pointer">
            ⬆ Restore Backup
            <input id="inputRestoreJson" type="file" accept=".json,application/json" class="hidden" />
          </label>
        </div>
        <button id="btnToggleDark" class="w-full py-2 rounded-xl bg-slate-200 dark:bg-slate-800 text-xs font-semibold">🌓 Toggle Dark Mode</button>
      </div>
    </div>
  `;
}

function renderModals() {
  if (state.modal === 'add_person') {
    return `
      <div class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
        <div class="bg-white dark:bg-slate-900 rounded-2xl w-full max-w-md p-5 space-y-3">
          <h3 class="font-bold text-lg">Add New Person</h3>
          <form id="personForm" class="space-y-2.5">
            <input name="name" required placeholder="Name (English or Urdu) *" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm urdu-text" />
            <input name="phone" placeholder="Phone (03XX-XXXXXXX)" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm" />
            <div class="grid grid-cols-2 gap-2">
              <input name="opening_balance" type="number" step="0.01" value="0" placeholder="Opening Bal" class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm" />
              <select name="opening_type" class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                <option value="TO_GET">They owe me</option>
                <option value="TO_GIVE">I owe them</option>
              </select>
            </div>
            <div class="flex justify-end gap-2 pt-2">
              <button type="button" id="btnCloseModal" class="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-sm">Cancel</button>
              <button type="submit" class="px-5 py-2 rounded-xl bg-brand-700 text-white text-sm font-semibold">Save</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }
  if (state.modal === 'add_khata') {
    const d = state.dash;
    const isAdj = state.modalEntryType === 'ADJUSTMENT_MINUS' || state.modalEntryType === 'ADJUSTMENT_PLUS';
    return `
      <div class="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
        <div class="bg-white dark:bg-slate-900 rounded-2xl w-full max-w-md p-5 space-y-3">
          <h3 class="font-bold text-lg">Khata Entry — ${esc(state.modalEntryType)}</h3>
          <form id="khataEntryForm" class="space-y-2.5">
            ${state.selectedContactId ? `<input type="hidden" name="contact_id" value="${state.selectedContactId}" />` : `
              <select name="contact_id" required class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                <option value="">Select person...</option>
                ${d.contacts.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('')}
              </select>
            `}
            <div class="grid grid-cols-2 gap-2">
              <input type="date" name="date" value="${todayIso()}" required class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm" />
              <input type="number" step="0.01" min="0.01" name="amount" required placeholder="Amount *" class="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm font-bold" />
            </div>
            ${isAdj ? `
              <select name="entry_type" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                <option value="ADJUSTMENT_MINUS">Decrease what they owe me</option>
                <option value="ADJUSTMENT_PLUS">Increase what they owe me</option>
              </select>
            ` : `
              <input type="hidden" name="entry_type" value="${state.modalEntryType}" />
              <select name="account_id" required class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm">
                ${d.accounts.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}
              </select>
            `}
            <input name="description" placeholder="Note / reason" class="w-full px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 bg-transparent text-sm urdu-text" />
            <div class="flex justify-end gap-2 pt-2">
              <button type="button" id="btnCloseModal" class="px-4 py-2 rounded-xl bg-slate-100 dark:bg-slate-800 text-sm">Cancel</button>
              <button type="submit" class="px-5 py-2 rounded-xl bg-brand-700 text-white text-sm font-semibold">Save</button>
            </div>
          </form>
        </div>
      </div>
    `;
  }
  return '';
}

function renderBottomNav() {
  const items = [
    ['home', '🏠', 'Home'],
    ['daily', '💸', 'Daily'],
    ['khata', '📒', 'Khata'],
    ['reports', '📑', 'Reports'],
    ['settings', '⚙️', 'Sync'],
  ];
  return `
    <nav class="fixed bottom-0 inset-x-0 z-30 bg-white dark:bg-slate-900 border-t border-slate-200 dark:border-slate-800 flex justify-around py-2">
      ${items.map(([k, icon, label]) => `
        <button data-nav="${k}" class="flex flex-col items-center text-xs px-3 py-0.5 ${state.tab === k || (k === 'khata' && state.tab === 'person') ? 'text-brand-700 font-bold' : 'text-slate-500'}">
          <span class="text-lg leading-none">${icon}</span>
          <span class="mt-0.5">${label}</span>
        </button>
      `).join('')}
    </nav>
  `;
}

function render() {
  let body = '';
  if (state.tab === 'home') body = renderHome();
  else if (state.tab === 'daily') body = renderDaily();
  else if (state.tab === 'khata') body = renderKhata();
  else if (state.tab === 'person') body = renderPersonDetail();
  else if (state.tab === 'reports') body = renderReports();
  else if (state.tab === 'settings') body = renderSettings();

  const toastHtml = state.toast ? `
    <div class="fixed bottom-20 right-4 left-4 z-50 px-4 py-3 rounded-xl shadow-lg text-sm font-semibold text-white ${state.toast.type === 'error' ? 'bg-rose-600' : state.toast.type === 'warning' ? 'bg-amber-600' : 'bg-emerald-600'}">
      ${esc(state.toast.msg)}
    </div>
  ` : '';

  document.getElementById('app').innerHTML = `
    ${renderHeader()}
    <main class="flex-1 p-4 pb-24 max-w-2xl w-full mx-auto">${body}</main>
    ${renderBottomNav()}
    ${renderModals()}
    ${toastHtml}
  `;
  bindEvents();
}

function bindEvents() {
  document.getElementById('btnSyncNow')?.addEventListener('click', () => triggerSync(false));

  document.querySelectorAll('[data-nav]').forEach((el) => {
    el.addEventListener('click', () => {
      state.tab = el.getAttribute('data-nav');
      if (state.tab !== 'person') state.selectedContactId = null;
      render();
    });
  });

  document.querySelectorAll('[data-quick-tx]').forEach((el) => {
    el.addEventListener('click', () => {
      state.txType = el.getAttribute('data-quick-tx');
      state.tab = 'daily';
      render();
    });
  });

  document.querySelectorAll('[data-quick-khata]').forEach((el) => {
    el.addEventListener('click', () => {
      state.selectedContactId = null;
      state.modalEntryType = el.getAttribute('data-quick-khata');
      state.modal = 'add_khata';
      render();
    });
  });

  document.querySelectorAll('[data-set-txtype]').forEach((el) => {
    el.addEventListener('click', () => {
      state.txType = el.getAttribute('data-set-txtype');
      render();
    });
  });

  document.getElementById('txForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await saveRecord('transactions', {
      date: fd.get('date'),
      type: state.txType,
      amount: Number(fd.get('amount')),
      account_id: fd.get('account_id'),
      to_account_id: state.txType === 'transfer' ? fd.get('to_account_id') : null,
      category_id: state.txType !== 'transfer' ? fd.get('category_id') : null,
      description: fd.get('description') || '',
      ledger_tag: 'personal',
    });
    showToast('Saved locally!');
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
    if (state.online && state.supaUrl) triggerSync(true);
  });

  document.querySelectorAll('[data-del-tx]').forEach((el) => {
    el.addEventListener('click', async () => {
      await softDeleteRecord('transactions', el.getAttribute('data-del-tx'));
      showToast('Deleted.');
      await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
      if (state.online && state.supaUrl) triggerSync(true);
    });
  });

  document.getElementById('btnDelPerson')?.addEventListener('click', async () => {
    if (!state.selectedContactId) return;
    await softDeleteRecord('contacts', state.selectedContactId);
    state.selectedContactId = null;
    state.tab = 'khata';
    showToast('Person removed.');
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
    if (state.online && state.supaUrl) triggerSync(true);
  });

  document.querySelectorAll('[data-del-ke]').forEach((el) => {
    el.addEventListener('click', async () => {
      await softDeleteRecord('khata_entries', el.getAttribute('data-del-ke'));
      showToast('Entry deleted.');
      await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
      if (state.online && state.supaUrl) triggerSync(true);
    });
  });

  document.getElementById('khataSearchInput')?.addEventListener('input', (e) => {
    state.khataSearch = e.target.value;
    render();
  });

  document.querySelectorAll('[data-khata-filter]').forEach((el) => {
    el.addEventListener('click', () => {
      state.khataFilter = el.getAttribute('data-khata-filter');
      render();
    });
  });

  document.querySelectorAll('[data-open-person]').forEach((el) => {
    el.addEventListener('click', () => {
      state.selectedContactId = el.getAttribute('data-open-person');
      state.tab = 'person';
      render();
    });
  });

  document.getElementById('btnOpenAddPerson')?.addEventListener('click', () => {
    state.modal = 'add_person';
    render();
  });

  document.querySelectorAll('[data-person-entry]').forEach((el) => {
    el.addEventListener('click', () => {
      state.modalEntryType = el.getAttribute('data-person-entry');
      state.modal = 'add_khata';
      render();
    });
  });

  document.getElementById('btnCloseModal')?.addEventListener('click', () => {
    state.modal = null;
    render();
  });

  document.getElementById('personForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const saved = await saveRecord('contacts', {
      name: fd.get('name'),
      phone: fd.get('phone') || '',
      whatsapp_number: fd.get('phone') || '',
      opening_balance: Number(fd.get('opening_balance') || 0),
      opening_type: fd.get('opening_type') || 'TO_GET',
      is_active: true,
    });
    state.modal = null;
    state.selectedContactId = saved.id;
    state.tab = 'person';
    showToast('Person added!');
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
  });

  document.getElementById('khataEntryForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await saveRecord('khata_entries', {
      contact_id: fd.get('contact_id'),
      date: fd.get('date'),
      entry_type: fd.get('entry_type'),
      amount: Number(fd.get('amount')),
      account_id: fd.get('account_id') || null,
      description: fd.get('description') || '',
    });
    state.modal = null;
    showToast('Khata entry saved!');
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
    if (state.online && state.supaUrl) triggerSync(true);
  });

  document.getElementById('supaForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await saveSupabaseCredentials(fd.get('url'), fd.get('key'));
    showToast('Supabase credentials saved!');
    await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
  });

  document.getElementById('btnTestSupa')?.addEventListener('click', async () => {
    const form = document.getElementById('supaForm');
    const fd = new FormData(form);
    try {
      await testSupabaseConnection(fd.get('url'), fd.get('key'));
      showToast('Connected to Supabase successfully!');
    } catch (e) {
      showToast('Connection failed: ' + e.message, 'error');
    }
  });

  document.getElementById('btnExportJson')?.addEventListener('click', async () => {
    const data = await exportAllJson();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `khata_mobile_backup_${todayIso()}.json`;
    a.click();
    showToast('Backup downloaded!');
  });

  document.getElementById('inputRestoreJson')?.addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const count = await restoreAllJson(parsed);
      showToast(`Restored ${count} record(s) successfully!`);
      await refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
    } catch (err) {
      showToast('Restore failed: ' + err.message, 'error');
    }
  });

  document.getElementById('btnToggleDark')?.addEventListener('click', () => {
    document.documentElement.classList.toggle('dark');
  });
}

window.addEventListener('online', () => {
  state.online = true;
  render();
  triggerSync(true);
});
window.addEventListener('offline', () => {
  state.online = false;
  render();
});

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}

refreshData().then(() => {
  if (state.online && state.supaUrl) triggerSync(true);
});
