"""Automated test suite covering all 11 mandatory checks in Section 13."""
import os
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import attempt_login, generate_recovery_key, hash_password, normalize_recovery_key
from app.config import resolve_default_data_dir
from app.database import Base, get_session_factory, init_db
from app.models import Account, Category, Contact, KhataEntry, Transaction, User
from app.services.backup import create_backup, restore_from_backup, run_integrity_check
from app.services.balances import get_account_balance, get_person_balance
from app.services.ledger import get_person_ledger
from app.services.pdf import generate_person_ledger_pdf
from app.services.whatsapp import normalize_whatsapp_number


@pytest.fixture()
def temp_db(tmp_path: Path):
    db_file = tmp_path / "test_khata.db"
    os.environ["KHATA_TEST_DB_PATH"] = str(db_file)
    init_db(db_file)
    SessionLocal = get_session_factory()
    db = SessionLocal()
    try:
        yield db, db_file, tmp_path
    finally:
        db.close()
        os.environ.pop("KHATA_TEST_DB_PATH", None)


def _get_cash_and_bank(db):
    cash = db.query(Account).filter(Account.name == "Cash").first()
    bank = db.query(Account).filter(Account.name == "Bank").first()
    return cash, bank


def _make_contact(db, name="Test Person", opening_balance=0.0, opening_type="TO_GET"):
    c = Contact(
        name=name,
        phone="0300-1234567",
        whatsapp_number="0300-1234567",
        opening_balance=opening_balance,
        opening_type=opening_type,
        is_active=True,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


# Test 1: Person balance after each of the six entry types
def test_person_balance_all_six_entry_types(temp_db):
    db, _, _ = temp_db
    cash, _ = _get_cash_and_bank(db)
    c = _make_contact(db, "Ali", opening_balance=1000.0, opening_type="TO_GET")

    entries = [
        ("GIVEN", 5000.0, cash.id),           # +5000 -> 6000
        ("RECEIVED", 2000.0, cash.id),        # -2000 -> 4000
        ("TAKEN", 1500.0, cash.id),           # -1500 -> 2500
        ("PAID", 500.0, cash.id),             # +500  -> 3000
        ("ADJUSTMENT_PLUS", 300.0, None),     # +300  -> 3300
        ("ADJUSTMENT_MINUS", 800.0, None),    # -800  -> 2500
    ]
    for et, amt, acc_id in entries:
        db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type=et, amount=amt, account_id=acc_id))
    db.commit()

    bal = get_person_balance(db, c.id)
    assert bal["net_balance"] == 2500.0
    assert bal["status"] == "TO_GET"


# Test 2: Part payment then full payment -> balance becomes zero
def test_part_then_full_payment_settles_to_zero(temp_db):
    db, _, _ = temp_db
    cash, _ = _get_cash_and_bank(db)
    c = _make_contact(db, "Bilal")

    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="GIVEN", amount=10000.0, account_id=cash.id))
    db.commit()
    assert get_person_balance(db, c.id)["net_balance"] == 10000.0

    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="RECEIVED", amount=4000.0, account_id=cash.id))
    db.commit()
    assert get_person_balance(db, c.id)["net_balance"] == 6000.0

    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="RECEIVED", amount=6000.0, account_id=cash.id))
    db.commit()
    bal = get_person_balance(db, c.id)
    assert bal["net_balance"] == 0.0
    assert bal["status"] == "SETTLED"


# Test 3: Over-payment flips balance direction correctly
def test_overpayment_flips_balance_direction(temp_db):
    db, _, _ = temp_db
    cash, _ = _get_cash_and_bank(db)
    c = _make_contact(db, "Usman")

    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="GIVEN", amount=5000.0, account_id=cash.id))
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="RECEIVED", amount=7500.0, account_id=cash.id))
    db.commit()

    bal = get_person_balance(db, c.id)
    assert bal["net_balance"] == -2500.0
    assert bal["status"] == "TO_GIVE"
    assert bal["abs_balance"] == 2500.0


# Test 4: Account balance after income, expense, transfer, GIVEN, RECEIVED, TAKEN, PAID
def test_account_balance_all_movements(temp_db):
    db, _, _ = temp_db
    cash, bank = _get_cash_and_bank(db)
    cash.opening_balance = 10000.0
    bank.opening_balance = 5000.0
    c = _make_contact(db, "Party")
    db.commit()

    inc_cat = db.query(Category).filter(Category.type == "income").first()
    exp_cat = db.query(Category).filter(Category.type == "expense").first()

    # Transactions on Cash
    db.add(Transaction(date=date.today(), type="income", amount=3000.0, account_id=cash.id, category_id=inc_cat.id))     # 13000
    db.add(Transaction(date=date.today(), type="expense", amount=1200.0, account_id=cash.id, category_id=exp_cat.id))    # 11800
    db.add(Transaction(date=date.today(), type="transfer", amount=2000.0, account_id=cash.id, to_account_id=bank.id))    # Cash 9800, Bank 7000
    # Khata entries on Cash
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="GIVEN", amount=1000.0, account_id=cash.id))        # 8800
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="RECEIVED", amount=400.0, account_id=cash.id))      # 9200
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="TAKEN", amount=1500.0, account_id=cash.id))        # 10700
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="PAID", amount=700.0, account_id=cash.id))          # 10000
    # Adjustments must NOT affect account balance
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="ADJUSTMENT_PLUS", amount=9999.0, account_id=None))
    db.add(KhataEntry(contact_id=c.id, date=date.today(), entry_type="ADJUSTMENT_MINUS", amount=5000.0, account_id=None))
    db.commit()

    assert get_account_balance(db, cash.id) == 10000.0
    assert get_account_balance(db, bank.id) == 7000.0


# Test 5: Ledger running balance and opening balance carry-forward for date ranges
def test_ledger_opening_balance_carry_forward(temp_db):
    db, _, _ = temp_db
    cash, _ = _get_cash_and_bank(db)
    c = _make_contact(db, "Hamza", opening_balance=5000.0, opening_type="TO_GET")

    db.add(KhataEntry(contact_id=c.id, date=date(2026, 1, 5), entry_type="GIVEN", amount=10000.0, account_id=cash.id))
    db.add(KhataEntry(contact_id=c.id, date=date(2026, 1, 20), entry_type="RECEIVED", amount=6000.0, account_id=cash.id))
    # Inside February filter range:
    db.add(KhataEntry(contact_id=c.id, date=date(2026, 2, 2), entry_type="GIVEN", amount=3000.0, account_id=cash.id))
    db.add(KhataEntry(contact_id=c.id, date=date(2026, 2, 10), entry_type="RECEIVED", amount=5000.0, account_id=cash.id))
    db.commit()

    led = get_person_ledger(db, c.id, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28))
    # Opening carried forward = 5000 + 10000 - 6000 = 9000 Dr
    assert led["opening_balance"] == 9000.0
    assert led["rows"][0]["running_balance"] == 9000.0
    assert "9,000 Dr" in led["rows"][0]["running_label"]
    # Feb rows: +3000 -> 12000 Dr, -5000 -> 7000 Dr
    assert led["total_debit"] == 3000.0
    assert led["total_credit"] == 5000.0
    assert led["closing_balance"] == 7000.0
    assert "7,000 Dr" in led["closing_label"]


# Test 6: Login lock after 5 failed attempts
def test_login_lock_after_five_failed_attempts(temp_db):
    db, _, _ = temp_db
    rk = generate_recovery_key()
    user = User(
        username="owner",
        password_hash=hash_password("secret123"),
        recovery_key_hash=hash_password(normalize_recovery_key(rk)),
        failed_attempts=0,
    )
    db.add(user)
    db.commit()

    for i in range(4):
        ok, u, msg = attempt_login(db, "owner", "wrongpass")
        assert not ok
        assert "remaining" in msg.lower()

    # 5th wrong attempt triggers lock
    ok, u, msg = attempt_login(db, "owner", "wrongpass")
    assert not ok
    assert "locked" in msg.lower()

    # Even the CORRECT password must be rejected while locked
    ok, u, msg = attempt_login(db, "owner", "secret123")
    assert not ok
    assert "locked" in msg.lower()


# Test 7: Backup creates a valid file and integrity check passes
def test_backup_creates_valid_file_and_passes_integrity(temp_db):
    db, _, tmp_path = temp_db
    backup_dir = tmp_path / "backups"
    second_dir = tmp_path / "second_backups"
    res = create_backup(db, backup_type="manual", backup_dir_override=backup_dir, second_dir_override=second_dir)

    assert Path(res["file_path"]).exists()
    assert Path(res["second_copy_path"]).exists()
    assert res["pre_integrity_ok"] is True
    assert res["post_integrity_ok"] is True
    assert res["integrity_ok"] is True
    ok, msg = run_integrity_check(res["file_path"])
    assert ok is True


# Test 8: Restore returns exact same data and creates a safety copy first
def test_restore_returns_same_data_with_safety_backup(temp_db):
    db, db_file, tmp_path = temp_db
    backup_dir = tmp_path / "backups"

    c1 = _make_contact(db, "Before Backup Person", opening_balance=4500.0, opening_type="TO_GET")
    c1_id = c1.id
    b = create_backup(db, backup_type="manual", backup_dir_override=backup_dir)

    # Modify data after backup
    c2 = _make_contact(db, "After Backup Person", opening_balance=9999.0, opening_type="TO_GIVE")
    assert db.query(Contact).count() == 2

    # Restore from backup
    res = restore_from_backup(db, b["file_path"])
    assert res["restored"] is True
    assert res["integrity_ok"] is True
    assert Path(res["safety_backup_path"]).exists()
    assert "pre_restore" in res["safety_backup"]

    # Re-open fresh session and verify original data is back exactly
    SessionLocal = get_session_factory()
    fresh = SessionLocal()
    try:
        names = [x.name for x in fresh.query(Contact).all()]
        assert names == ["Before Backup Person"]
        assert get_person_balance(fresh, c1_id)["net_balance"] == 4500.0
    finally:
        fresh.close()


# Test 9: D: drive fallback logic
def test_d_drive_fallback_logic(tmp_path: Path):
    # Case 1: D: exists -> D:\KhataData
    p1, fb1, warn1 = resolve_default_data_dir(app_dir=Path(r"C:\MyApp"), d_drive_exists=True)
    assert str(p1) == r"D:\KhataData"
    assert fb1 is False
    assert warn1 == ""

    # Case 2: App is on D: and D: exists -> D:\KhataData
    p2, fb2, warn2 = resolve_default_data_dir(app_dir=Path(r"D:\Khata"), d_drive_exists=True)
    assert str(p2) == r"D:\KhataData"
    assert fb2 is False
    assert warn2 == ""

    # Case 3: D: does NOT exist -> fallback to <app>\data with warning
    p3, fb3, warn3 = resolve_default_data_dir(app_dir=tmp_path, d_drive_exists=False)
    assert p3 == tmp_path / "data"
    assert fb3 is True
    assert "D: drive not found" in warn3


# Test 10: Phone number conversion to WhatsApp format
def test_whatsapp_phone_normalization():
    assert normalize_whatsapp_number("0300-1234567") == "923001234567"
    assert normalize_whatsapp_number("0321 7654321") == "923217654321"
    assert normalize_whatsapp_number("+92 333-4567890") == "923334567890"
    assert normalize_whatsapp_number("00923459876543") == "923459876543"
    assert normalize_whatsapp_number("3001234567") == "923001234567"
    assert normalize_whatsapp_number("") == ""


# Test 11: PDF generation does not fail with Urdu names
def test_pdf_generation_with_urdu_names(temp_db):
    db, _, _ = temp_db
    cash, _ = _get_cash_and_bank(db)
    c = _make_contact(db, "محمد علی رضا (Ali Raza)")
    db.add(
        KhataEntry(
            contact_id=c.id,
            date=date.today(),
            entry_type="GIVEN",
            amount=15000.0,
            account_id=cash.id,
            description="نقد رقم ادھار دی گئی",
            reference_no="UR-01",
        )
    )
    db.commit()

    led = get_person_ledger(db, c.id)
    pdf_bytes = generate_person_ledger_pdf(db, led)
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 1000
    assert pdf_bytes.startswith(b"%PDF")
