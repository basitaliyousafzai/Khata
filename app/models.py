from datetime import datetime, date
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    Date,
    DateTime,
    Text,
    ForeignKey,
)
from sqlalchemy.orm import relationship

from app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    recovery_key_hash = Column(String(255), nullable=False)
    failed_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False, unique=True)
    type = Column(String(30), nullable=False, default="cash")  # cash/bank/wallet/other
    account_number = Column(String(120), nullable=True, default="")
    opening_balance = Column(Float, nullable=False, default=0.0)
    opening_date = Column(Date, nullable=False, default=date.today)
    is_active = Column(Boolean, default=True, nullable=False)
    is_demo = Column(Boolean, default=False, nullable=False)
    sync_id = Column(String(80), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    type = Column(String(20), nullable=False)  # expense / income
    icon = Column(String(50), nullable=True, default="tag")
    monthly_budget = Column(Float, nullable=True, default=0.0)
    is_active = Column(Boolean, default=True, nullable=False)
    sync_id = Column(String(80), nullable=True, index=True)


class Contact(Base):
    __tablename__ = "contacts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False, index=True)
    phone = Column(String(50), nullable=True, default="")
    whatsapp_number = Column(String(50), nullable=True, default="")
    address = Column(Text, nullable=True, default="")
    cnic = Column(String(30), nullable=True, default="")
    notes = Column(Text, nullable=True, default="")
    opening_balance = Column(Float, nullable=False, default=0.0)
    opening_type = Column(String(20), nullable=False, default="TO_GET")  # TO_GET / TO_GIVE
    is_active = Column(Boolean, default=True, nullable=False)
    is_demo = Column(Boolean, default=False, nullable=False)
    sync_id = Column(String(80), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    khata_entries = relationship("KhataEntry", back_populates="contact")
    reminders = relationship("Reminder", back_populates="contact")


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False, index=True)
    type = Column(String(20), nullable=False, index=True)  # expense / income / transfer
    amount = Column(Float, nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    to_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    description = Column(Text, nullable=True, default="")
    ledger_tag = Column(String(20), nullable=False, default="personal")  # personal / other
    attachment_path = Column(String(300), nullable=True, default="")
    is_recurring = Column(Boolean, default=False, nullable=False)
    recurring_frequency = Column(String(20), nullable=True, default="")  # weekly/monthly/yearly
    is_deleted = Column(Boolean, default=False, nullable=False, index=True)
    is_demo = Column(Boolean, default=False, nullable=False)
    sync_id = Column(String(80), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    account = relationship("Account", foreign_keys=[account_id])
    to_account = relationship("Account", foreign_keys=[to_account_id])
    category = relationship("Category")


class KhataEntry(Base):
    __tablename__ = "khata_entries"

    id = Column(Integer, primary_key=True, index=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    due_date = Column(Date, nullable=True, index=True)
    # GIVEN / RECEIVED / TAKEN / PAID / ADJUSTMENT_PLUS / ADJUSTMENT_MINUS
    entry_type = Column(String(30), nullable=False, index=True)
    amount = Column(Float, nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True, index=True)
    reference_no = Column(String(80), nullable=True, default="")
    description = Column(Text, nullable=True, default="")
    is_deleted = Column(Boolean, default=False, nullable=False, index=True)
    is_demo = Column(Boolean, default=False, nullable=False)
    sync_id = Column(String(80), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    contact = relationship("Contact", back_populates="khata_entries")
    account = relationship("Account")


class Settlement(Base):
    __tablename__ = "settlements"

    id = Column(Integer, primary_key=True, index=True)
    khata_entry_id = Column(Integer, ForeignKey("khata_entries.id"), nullable=False, index=True)
    payment_entry_id = Column(Integer, ForeignKey("khata_entries.id"), nullable=False, index=True)
    amount = Column(Float, nullable=False)
    date = Column(Date, nullable=False)
    note = Column(Text, nullable=True, default="")


class Reminder(Base):
    __tablename__ = "reminders"

    id = Column(Integer, primary_key=True, index=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=False, index=True)
    khata_entry_id = Column(Integer, ForeignKey("khata_entries.id"), nullable=True)
    remind_date = Column(Date, nullable=False, index=True)
    message = Column(Text, nullable=True, default="")
    is_done = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    contact = relationship("Contact", back_populates="reminders")


class BackupLog(Base):
    __tablename__ = "backups_log"

    id = Column(Integer, primary_key=True, index=True)
    file_name = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    type = Column(String(30), nullable=False)  # auto / manual / pre_restore
    size_bytes = Column(Integer, nullable=False, default=0)
    integrity_ok = Column(Boolean, nullable=False, default=True)
    second_copy_path = Column(String(500), nullable=True, default="")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True, default="")


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True)
    action = Column(String(40), nullable=False)  # CREATE / UPDATE / DELETE / RESTORE / etc.
    table_name = Column(String(80), nullable=False)
    record_id = Column(Integer, nullable=True)
    old_value = Column(Text, nullable=True, default="")
    new_value = Column(Text, nullable=True, default="")
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
