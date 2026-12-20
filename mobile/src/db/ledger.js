/**
 * Offline-First Balance & Ledger Calculations (mirrors KHATA_MASTER_SPEC.md).
 */
import { getAll } from './localDb.js';

export function roundMoney(val) {
  return Math.round((Number(val || 0) + Number.EPSILON) * 100) / 100;
}

export function formatMoney(val, symbol = 'Rs.') {
  const n = roundMoney(val);
  const neg = n < 0;
  const abs = Math.abs(n);
  const isWhole = Math.abs(abs - Math.floor(abs)) < 0.001;
  const parts = abs.toFixed(isWhole ? 0 : 2).split('.');
  let intPart = parts[0];
  if (intPart.length > 3) {
    const last3 = intPart.slice(-3);
    let rest = intPart.slice(0, -3);
    const groups = [];
    while (rest.length > 2) {
      groups.unshift(rest.slice(-2));
      rest = rest.slice(0, -2);
    }
    if (rest) groups.unshift(rest);
    intPart = groups.join(',') + ',' + last3;
  }
  const num = parts.length > 1 ? `${intPart}.${parts[1]}` : intPart;
  return `${neg ? '-' : ''}${symbol} ${num}`;
}

export function formatDate(iso) {
  if (!iso) return '-';
  const m = String(iso).slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? `${m[3]}-${m[2]}-${m[1]}` : iso;
}

export function normalizeWhatsAppNumber(phone) {
  const digits = String(phone || '').replace(/\D/g, '');
  if (!digits) return '';
  if (digits.startsWith('00')) return digits.slice(2);
  if (digits.startsWith('0') && digits.length === 11) return '92' + digits.slice(1);
  if (digits.startsWith('3') && digits.length === 10) return '92' + digits;
  return digits;
}

export function buildWhatsAppUrl(phone, message) {
  const num = normalizeWhatsAppNumber(phone);
  const txt = encodeURIComponent(message || '');
  return num ? `https://wa.me/${num}?text=${txt}` : `https://wa.me/?text=${txt}`;
}

export function computePersonEffect(entryType, amount) {
  const amt = Number(amount || 0);
  if (entryType === 'GIVEN' || entryType === 'ADJUSTMENT_PLUS' || entryType === 'PAID') return amt;
  if (entryType === 'RECEIVED' || entryType === 'ADJUSTMENT_MINUS' || entryType === 'TAKEN') return -amt;
  return 0;
}

export function computeAccountEffect(entryType, amount) {
  const amt = Number(amount || 0);
  if (entryType === 'RECEIVED' || entryType === 'TAKEN') return amt;
  if (entryType === 'GIVEN' || entryType === 'PAID') return -amt;
  return 0;
}

export async function computeDashboardState() {
  const [accounts, categories, contacts, transactions, khataEntries] = await Promise.all([
    getAll('accounts'),
    getAll('categories'),
    getAll('contacts'),
    getAll('transactions'),
    getAll('khata_entries'),
  ]);

  // Account balances
  const accBalances = {};
  for (const a of accounts) {
    accBalances[a.id] = Number(a.opening_balance || 0);
  }
  for (const tx of transactions) {
    const amt = Number(tx.amount || 0);
    if (tx.type === 'income' && accBalances[tx.account_id] !== undefined) accBalances[tx.account_id] += amt;
    if (tx.type === 'expense' && accBalances[tx.account_id] !== undefined) accBalances[tx.account_id] -= amt;
    if (tx.type === 'transfer') {
      if (accBalances[tx.account_id] !== undefined) accBalances[tx.account_id] -= amt;
      if (accBalances[tx.to_account_id] !== undefined) accBalances[tx.to_account_id] += amt;
    }
  }
  for (const ke of khataEntries) {
    if (ke.account_id && accBalances[ke.account_id] !== undefined) {
      accBalances[ke.account_id] += computeAccountEffect(ke.entry_type, ke.amount);
    }
  }

  const accountsWithBal = accounts
    .filter((a) => a.is_active !== false)
    .map((a) => ({ ...a, balance: roundMoney(accBalances[a.id] || 0) }));
  const totalBalance = roundMoney(accountsWithBal.reduce((s, a) => s + a.balance, 0));

  // People balances
  const pplBal = {};
  for (const c of contacts) {
    const op = Number(c.opening_balance || 0);
    pplBal[c.id] = c.opening_type === 'TO_GIVE' ? -op : op;
  }
  for (const ke of khataEntries) {
    if (pplBal[ke.contact_id] !== undefined) {
      pplBal[ke.contact_id] += computePersonEffect(ke.entry_type, ke.amount);
    }
  }

  let totalToGet = 0;
  let totalToGive = 0;
  const peopleWithBal = contacts
    .filter((c) => c.is_active !== false)
    .map((c) => {
      const net = roundMoney(pplBal[c.id] || 0);
      const status = Math.abs(net) < 0.005 ? 'SETTLED' : net > 0 ? 'TO_GET' : 'TO_GIVE';
      if (net > 0.005) totalToGet += net;
      if (net < -0.005) totalToGive += Math.abs(net);
      return { ...c, net_balance: net, abs_balance: roundMoney(Math.abs(net)), status };
    })
    .sort((a, b) => a.name.localeCompare(b.name));

  return {
    accounts: accountsWithBal,
    categories,
    contacts: peopleWithBal,
    transactions: transactions.sort((a, b) => (b.date || '').localeCompare(a.date || '')),
    khataEntries: khataEntries.sort((a, b) => (b.date || '').localeCompare(a.date || '')),
    totalBalance,
    totalToGet: roundMoney(totalToGet),
    totalToGive: roundMoney(totalToGive),
    netWorth: roundMoney(totalBalance + totalToGet - totalToGive),
  };
}

export function buildPersonLedger(contact, entries, accountsMap) {
  const op = Number(contact.opening_balance || 0);
  let running = contact.opening_type === 'TO_GIVE' ? -op : op;
  let totalDebit = 0;
  let totalCredit = 0;

  const rows = [
    {
      id: 'opening',
      is_opening: true,
      date: '',
      particulars: 'Opening Balance',
      debit: 0,
      credit: 0,
      running_balance: roundMoney(running),
      running_label: formatDrCr(running),
    },
  ];

  const sorted = [...entries].sort((a, b) => (a.date || '').localeCompare(b.date || '') || (a.created_at || '').localeCompare(b.created_at || ''));
  for (const e of sorted) {
    const eff = computePersonEffect(e.entry_type, e.amount);
    const debit = eff > 0 ? roundMoney(eff) : 0;
    const credit = eff < 0 ? roundMoney(Math.abs(eff)) : 0;
    totalDebit = roundMoney(totalDebit + debit);
    totalCredit = roundMoney(totalCredit + credit);
    running = roundMoney(running + eff);
    const accName = e.account_id && accountsMap[e.account_id] ? accountsMap[e.account_id].name : '';
    rows.push({
      ...e,
      is_opening: false,
      particulars: e.description || `${e.entry_type}${accName ? ` (${accName})` : ''}`,
      debit,
      credit,
      running_balance: running,
      running_label: formatDrCr(running),
    });
  }

  return {
    rows,
    totalDebit,
    totalCredit,
    closingBalance: running,
    closingLabel: formatDrCr(running),
  };
}

export function formatDrCr(val) {
  const b = roundMoney(val);
  if (Math.abs(b) < 0.005) return '0 Settled';
  return b > 0 ? `${b.toLocaleString()} Dr` : `${Math.abs(b).toLocaleString()} Cr`;
}
