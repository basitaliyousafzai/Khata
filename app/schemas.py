"""Shared Pydantic schemas for request validation."""
from datetime import date
from typing import Optional, Literal
from pydantic import BaseModel, Field, field_validator
import re


def _validate_phone(v: Optional[str]) -> str:
    if not v:
        return ""
    cleaned = v.strip()
    if not re.match(r"^[0-9+\-\s()]{0,30}$", cleaned):
        raise ValueError("Phone number may only contain digits, +, -, spaces, and parentheses.")
    return cleaned


class SetupRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=60)
    password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=60)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)


class ResetPasswordRequest(BaseModel):
    username: str = Field(..., min_length=1)
    recovery_key: str = Field(..., min_length=8)
    new_password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)


class AccountCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: Literal["cash", "bank", "wallet", "other"] = "cash"
    account_number: Optional[str] = ""
    opening_balance: float = 0.0
    opening_date: Optional[date] = None


class AccountUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    type: Optional[Literal["cash", "bank", "wallet", "other"]] = None
    account_number: Optional[str] = None
    opening_balance: Optional[float] = None
    opening_date: Optional[date] = None
    is_active: Optional[bool] = None


class AccountReconcileRequest(BaseModel):
    actual_balance: float
    date: Optional[date] = None
    note: Optional[str] = "Balance reconciliation adjustment"


class CategoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: Literal["expense", "income"]
    icon: Optional[str] = "tag"
    monthly_budget: Optional[float] = Field(0.0, ge=0)


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    icon: Optional[str] = None
    monthly_budget: Optional[float] = Field(None, ge=0)
    is_active: Optional[bool] = None


class ContactCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    phone: Optional[str] = ""
    whatsapp_number: Optional[str] = ""
    address: Optional[str] = ""
    cnic: Optional[str] = ""
    notes: Optional[str] = ""
    opening_balance: float = Field(0.0, ge=0)
    opening_type: Literal["TO_GET", "TO_GIVE"] = "TO_GET"
    force_duplicate: bool = False

    @field_validator("phone", "whatsapp_number")
    @classmethod
    def check_phone(cls, v):
        return _validate_phone(v)


class ContactUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=200)
    phone: Optional[str] = None
    whatsapp_number: Optional[str] = None
    address: Optional[str] = None
    cnic: Optional[str] = None
    notes: Optional[str] = None
    opening_balance: Optional[float] = Field(None, ge=0)
    opening_type: Optional[Literal["TO_GET", "TO_GIVE"]] = None
    is_active: Optional[bool] = None

    @field_validator("phone", "whatsapp_number")
    @classmethod
    def check_phone(cls, v):
        if v is None:
            return None
        return _validate_phone(v)


class TransactionCreate(BaseModel):
    date: date
    type: Literal["expense", "income", "transfer"]
    amount: float = Field(..., gt=0)
    account_id: int
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    description: Optional[str] = ""
    ledger_tag: Literal["personal", "other"] = "personal"
    is_recurring: bool = False
    recurring_frequency: Optional[str] = ""


class TransactionUpdate(BaseModel):
    date: Optional[date] = None
    type: Optional[Literal["expense", "income", "transfer"]] = None
    amount: Optional[float] = Field(None, gt=0)
    account_id: Optional[int] = None
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    description: Optional[str] = None
    ledger_tag: Optional[Literal["personal", "other"]] = None
    is_recurring: Optional[bool] = None
    recurring_frequency: Optional[str] = None


class KhataEntryCreate(BaseModel):
    contact_id: int
    date: date
    due_date: Optional[date] = None
    entry_type: Literal[
        "GIVEN",
        "RECEIVED",
        "TAKEN",
        "PAID",
        "ADJUSTMENT_PLUS",
        "ADJUSTMENT_MINUS",
    ]
    amount: float = Field(..., gt=0)
    account_id: Optional[int] = None
    reference_no: Optional[str] = ""
    description: Optional[str] = ""
    apply_to_entry_id: Optional[int] = None  # optional settlement link


class KhataEntryUpdate(BaseModel):
    date: Optional[date] = None
    due_date: Optional[date] = None
    entry_type: Optional[
        Literal[
            "GIVEN",
            "RECEIVED",
            "TAKEN",
            "PAID",
            "ADJUSTMENT_PLUS",
            "ADJUSTMENT_MINUS",
        ]
    ] = None
    amount: Optional[float] = Field(None, gt=0)
    account_id: Optional[int] = None
    reference_no: Optional[str] = None
    description: Optional[str] = None


class ReminderCreate(BaseModel):
    contact_id: int
    khata_entry_id: Optional[int] = None
    remind_date: date
    message: Optional[str] = ""


class PasswordConfirmRequest(BaseModel):
    password: str = Field(..., min_length=1)


class SettingsUpdateRequest(BaseModel):
    business_name: Optional[str] = None
    business_phone: Optional[str] = None
    business_address: Optional[str] = None
    currency: Optional[str] = None
    currency_symbol: Optional[str] = None
    number_format: Optional[Literal["south_asian", "standard"]] = None
    date_format: Optional[str] = None
    auto_logout_minutes: Optional[int] = Field(None, ge=1, le=240)
    backup_time: Optional[str] = None
    backup_keep_count: Optional[int] = Field(None, ge=1, le=365)
    backup_auto_enabled: Optional[bool] = None
    backup_encrypt_enabled: Optional[bool] = None
    backup_zip_password: Optional[str] = None
    whatsapp_template_reminder: Optional[str] = None
    whatsapp_template_received: Optional[str] = None
    whatsapp_template_given: Optional[str] = None
    allow_lan: Optional[bool] = None
    second_backup_dir: Optional[str] = None
    backup_dir: Optional[str] = None


class MoveDataDirRequest(BaseModel):
    new_data_dir: str = Field(..., min_length=2)
    new_backup_dir: Optional[str] = None
    move_existing: bool = True
    password: str = Field(..., min_length=1)
