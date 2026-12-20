"""Load and remove demo/sample data as specified in Section 13."""
from datetime import date, timedelta
from typing import Dict

from sqlalchemy.orm import Session

from app.models import Account, Category, Contact, KhataEntry, Settlement, Transaction


def load_demo_data(db: Session) -> Dict[str, int]:
    """Load realistic Pakistani sample data marked with is_demo=True."""
    # Avoid duplicating if already loaded
    if db.query(Contact).filter(Contact.is_demo == True).count() > 0:  # noqa: E712
        return {"already_loaded": 1, "accounts": 0, "contacts": 0, "transactions": 0, "khata_entries": 0}

    today = date.today()

    # 3 accounts with opening balances (update Cash/Bank/JazzCash if present or create)
    acc_map = {}
    for name, atype, op_bal in [
        ("Cash", "cash", 45000.0),
        ("Bank", "bank", 185000.0),
        ("JazzCash", "wallet", 22500.0),
    ]:
        acc = db.query(Account).filter(Account.name == name).first()
        if acc:
            if acc.opening_balance == 0:
                acc.opening_balance = op_bal
                acc.opening_date = today - timedelta(days=65)
            acc_map[name] = acc
        else:
            acc = Account(
                name=name,
                type=atype,
                opening_balance=op_bal,
                opening_date=today - timedelta(days=65),
                is_active=True,
                is_demo=True,
            )
            db.add(acc)
            db.flush()
            acc_map[name] = acc

    cash = acc_map["Cash"]
    bank = acc_map["Bank"]
    jc = acc_map["JazzCash"]

    # Categories lookup
    cats = {(c.type, c.name): c for c in db.query(Category).all()}

    def get_cat(ctype, cname):
        return cats.get((ctype, cname)) or next((c for (t, _), c in cats.items() if t == ctype), None)

    # 5 people (Urdu-friendly + English names, some owing me, some I owe)
    contacts_data = [
        ("Ali Raza (علی رضا)", "0300-1234567", "Model Town, Lahore", 12000.0, "TO_GET", "Regular customer"),
        ("Bilal Ahmed", "0321-7654321", "Gulberg III, Lahore", 0.0, "TO_GET", "Wholesale buyer"),
        ("Hamza Malik (حمزہ ملک)", "0333-4567890", "Johar Town, Lahore", 5000.0, "TO_GIVE", "Supplier"),
        ("Usman Tariq", "0345-9876543", "DHA Phase 5, Lahore", 0.0, "TO_GET", "Friend - loan"),
        ("Zainab Store", "0312-2223344", "Liberty Market, Lahore", 0.0, "TO_GIVE", "Grocery credit"),
    ]
    people = []
    for name, phone, addr, op, otype, notes in contacts_data:
        c = Contact(
            name=name,
            phone=phone,
            whatsapp_number=phone,
            address=addr,
            notes=notes,
            opening_balance=op,
            opening_type=otype,
            is_active=True,
            is_demo=True,
        )
        db.add(c)
        people.append(c)
    db.flush()

    ali, bilal, hamza, usman, zainab = people

    # 30 expense/income/transfer entries across 2 months
    tx_rows = [
        (55, "income", 120000, bank, None, "Salary", "Monthly Salary", "personal"),
        (54, "expense", 35000, bank, None, "Rent", "House Rent", "personal"),
        (52, "expense", 8500, bank, None, "Utilities", "Electricity Bill", "personal"),
        (50, "expense", 3200, jc, None, "Mobile/Internet", "Fiber Internet", "personal"),
        (48, "expense", 4500, cash, None, "Food", "Monthly Groceries", "personal"),
        (46, "expense", 2800, cash, None, "Fuel", "Petrol refill", "personal"),
        (44, "income", 25000, cash, None, "Business", "Freelance / Side Sale", "other"),
        (42, "expense", 1600, cash, None, "Food", "Dinner with family", "personal"),
        (40, "expense", 3500, bank, None, "Medical", "Pharmacy & Checkup", "personal"),
        (38, "transfer", 15000, bank, cash, None, "ATM Withdrawal", "personal"),
        (36, "expense", 6000, cash, None, "Education", "Tuition / Books", "personal"),
        (34, "expense", 2200, cash, None, "Transport", "Ride & Commute", "personal"),
        (32, "income", 18000, jc, None, "Sale", "Online Sale Payment", "other"),
        (30, "expense", 5400, bank, None, "Shopping", "Clothing", "personal"),
        (28, "expense", 3000, cash, None, "Family", "Parents support", "personal"),
        (25, "income", 125000, bank, None, "Salary", "Monthly Salary", "personal"),
        (24, "expense", 35000, bank, None, "Rent", "House Rent", "personal"),
        (22, "expense", 9200, bank, None, "Utilities", "Electricity & Gas", "personal"),
        (20, "expense", 3200, jc, None, "Mobile/Internet", "Fiber Internet", "personal"),
        (18, "expense", 5100, cash, None, "Food", "Weekly Groceries", "personal"),
        (16, "expense", 2900, cash, None, "Fuel", "Petrol refill", "personal"),
        (14, "income", 14500, cash, None, "Business", "Commission earned", "other"),
        (12, "expense", 1800, jc, None, "Entertainment", "Cinema & Tea", "personal"),
        (10, "expense", 4200, cash, None, "Food", "Fruits & Vegetables", "personal"),
        (8, "expense", 2400, cash, None, "Medical", "Medicines", "personal"),
        (6, "transfer", 20000, bank, jc, None, "Top-up JazzCash", "personal"),
        (5, "expense", 7500, bank, None, "Business Expense", "Packaging supplies", "other"),
        (3, "expense", 1500, cash, None, "Transport", "Fuel & Parking", "personal"),
        (2, "income", 5000, cash, None, "Refund", "Vendor refund", "other"),
        (0, "expense", 850, cash, None, "Food", "Lunch & Chai", "personal"),
    ]
    tx_count = 0
    for days_ago, ttype, amt, acc, to_acc, cname, desc, tag in tx_rows:
        cat = get_cat(ttype, cname) if cname else None
        db.add(
            Transaction(
                date=today - timedelta(days=days_ago),
                type=ttype,
                amount=float(amt),
                account_id=acc.id,
                to_account_id=to_acc.id if to_acc else None,
                category_id=cat.id if cat else None,
                description=desc,
                ledger_tag=tag,
                is_recurring=(cname in ("Rent", "Mobile/Internet")),
                recurring_frequency="monthly" if cname in ("Rent", "Mobile/Internet") else "",
                is_demo=True,
            )
        )
        tx_count += 1

    # Khata entries showcasing part payment, over-payment, adjustment, overdue, due soon
    khata_count = 0
    # 1. Ali Raza: overdue GIVEN + part payment RECEIVED
    e_ali_given = KhataEntry(
        contact_id=ali.id,
        date=today - timedelta(days=40),
        due_date=today - timedelta(days=10),  # Overdue!
        entry_type="GIVEN",
        amount=25000.0,
        account_id=cash.id,
        reference_no="001",
        description="Goods supplied on credit",
        is_demo=True,
    )
    db.add(e_ali_given)
    db.flush()
    e_ali_recv = KhataEntry(
        contact_id=ali.id,
        date=today - timedelta(days=18),
        entry_type="RECEIVED",
        amount=10000.0,
        account_id=jc.id,
        reference_no="002",
        description="Part payment via JazzCash",
        is_demo=True,
    )
    db.add(e_ali_recv)
    db.flush()
    db.add(
        Settlement(
            khata_entry_id=e_ali_given.id,
            payment_entry_id=e_ali_recv.id,
            amount=10000.0,
            date=today - timedelta(days=18),
            note="Part settlement",
        )
    )
    # Adjustment discount on Ali
    db.add(
        KhataEntry(
            contact_id=ali.id,
            date=today - timedelta(days=5),
            entry_type="ADJUSTMENT_MINUS",
            amount=2000.0,
            account_id=None,
            reference_no="ADJ-1",
            description="Goodwill discount",
            is_demo=True,
        )
    )
    khata_count += 3

    # 2. Bilal Ahmed: due in 3 days + partial
    db.add(
        KhataEntry(
            contact_id=bilal.id,
            date=today - timedelta(days=15),
            due_date=today + timedelta(days=3),  # Due soon!
            entry_type="GIVEN",
            amount=18000.0,
            account_id=bank.id,
            reference_no="003",
            description="Invoice #1042",
            is_demo=True,
        )
    )
    db.add(
        KhataEntry(
            contact_id=bilal.id,
            date=today - timedelta(days=7),
            entry_type="RECEIVED",
            amount=6000.0,
            account_id=bank.id,
            reference_no="004",
            description="First installment",
            is_demo=True,
        )
    )
    khata_count += 2

    # 3. Hamza Malik: TAKEN (I borrowed) + PAID back partially
    db.add(
        KhataEntry(
            contact_id=hamza.id,
            date=today - timedelta(days=30),
            due_date=today - timedelta(days=4),  # Overdue payable
            entry_type="TAKEN",
            amount=20000.0,
            account_id=cash.id,
            reference_no="005",
            description="Short-term loan taken",
            is_demo=True,
        )
    )
    db.add(
        KhataEntry(
            contact_id=hamza.id,
            date=today - timedelta(days=12),
            entry_type="PAID",
            amount=8000.0,
            account_id=bank.id,
            reference_no="006",
            description="Partial repayment",
            is_demo=True,
        )
    )
    khata_count += 2

    # 4. Usman Tariq: Over-payment flips balance from TO_GET to TO_GIVE
    db.add(
        KhataEntry(
            contact_id=usman.id,
            date=today - timedelta(days=20),
            entry_type="GIVEN",
            amount=5000.0,
            account_id=cash.id,
            reference_no="007",
            description="Short loan given",
            is_demo=True,
        )
    )
    db.add(
        KhataEntry(
            contact_id=usman.id,
            date=today - timedelta(days=6),
            entry_type="RECEIVED",
            amount=7500.0,
            account_id=jc.id,
            reference_no="008",
            description="Paid extra (advance credit)",
            is_demo=True,
        )
    )
    khata_count += 2

    # 5. Zainab Store: Due today
    db.add(
        KhataEntry(
            contact_id=zainab.id,
            date=today - timedelta(days=14),
            due_date=today,  # Due today!
            entry_type="TAKEN",
            amount=9500.0,
            account_id=cash.id,
            reference_no="009",
            description="Store supplies on credit",
            is_demo=True,
        )
    )
    khata_count += 1

    db.commit()
    return {
        "already_loaded": 0,
        "accounts": 3,
        "contacts": len(people),
        "transactions": tx_count,
        "khata_entries": khata_count,
    }


def remove_demo_data(db: Session) -> Dict[str, int]:
    """Remove all records flagged is_demo=True cleanly."""
    demo_entries = db.query(KhataEntry).filter(KhataEntry.is_demo == True).all()  # noqa: E712
    demo_entry_ids = [e.id for e in demo_entries]
    set_del = 0
    if demo_entry_ids:
        set_del = (
            db.query(Settlement)
            .filter(
                (Settlement.khata_entry_id.in_(demo_entry_ids))
                | (Settlement.payment_entry_id.in_(demo_entry_ids))
            )
            .delete(synchronize_session=False)
        )
    ke_del = db.query(KhataEntry).filter(KhataEntry.is_demo == True).delete(synchronize_session=False)  # noqa: E712
    tx_del = db.query(Transaction).filter(Transaction.is_demo == True).delete(synchronize_session=False)  # noqa: E712
    ct_del = db.query(Contact).filter(Contact.is_demo == True).delete(synchronize_session=False)  # noqa: E712
    ac_del = db.query(Account).filter(Account.is_demo == True).delete(synchronize_session=False)  # noqa: E712
    db.commit()
    return {
        "settlements_removed": set_del,
        "khata_entries_removed": ke_del,
        "transactions_removed": tx_del,
        "contacts_removed": ct_del,
        "accounts_removed": ac_del,
    }
