"""Organization schemas aligned with company, shop, warehouse, employee, employee_shop_charge, sys_dict."""

from __future__ import annotations

from datetime import date
import re
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from app.core.constants import EmployeeGender, PlatformType, TaxpayerType
from app.schemas.base import AppSchema

ID_CARD_PATTERN = re.compile(r"^\d{17}[\dXx]$")
PHONE_PATTERN = re.compile(r"^1[3-9]\d{9}$")


class LegalEntityCreateSchema(AppSchema):
    entity_code: str = Field(default="", max_length=64)
    entity_name: str = Field(..., min_length=1, max_length=255)
    short_name: str = Field(default="", max_length=100)
    taxpayer_type: TaxpayerType = TaxpayerType.SMALL_SCALE
    tax_no: str = Field(default="", max_length=50)
    legal_person: str = Field(default="", max_length=50)
    bank_name: str = Field(default="", max_length=100)
    bank_account: str = Field(default="", max_length=50)
    bank_cnaps: str = Field(default="", max_length=20)
    contact_person: str = Field(default="", max_length=50)
    contact_phone: str = Field(default="", max_length=20)
    address: str = Field(default="", max_length=255)
    remark: str = Field(default="", max_length=255)
    status: int = Field(default=1, ge=0, le=1)


class LegalEntityUpdateSchema(AppSchema):
    entity_code: str | None = Field(default=None, max_length=64)
    entity_name: str | None = Field(default=None, min_length=1, max_length=255)
    short_name: str | None = Field(default=None, max_length=100)
    taxpayer_type: TaxpayerType | None = None
    tax_no: str | None = Field(default=None, max_length=50)
    legal_person: str | None = Field(default=None, max_length=50)
    bank_name: str | None = Field(default=None, max_length=100)
    bank_account: str | None = Field(default=None, max_length=50)
    bank_cnaps: str | None = Field(default=None, max_length=20)
    contact_person: str | None = Field(default=None, max_length=50)
    contact_phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=255)
    remark: str | None = Field(default=None, max_length=255)
    status: int | None = Field(default=None, ge=0, le=1)


class ShopCreateSchema(AppSchema):
    entity_id: int = Field(..., ge=1, description="所属公司主体ID（必填）")
    shop_name: str = Field(..., min_length=1, max_length=100)
    platform: PlatformType = PlatformType.OFFLINE
    shop_url: str = ""

    @field_validator("entity_id", mode="before")
    @classmethod
    def _normalize_create_entity_id(cls, value):
        if value in ("", None, 0, "0"):
            raise ValueError("请选择所属公司主体")
        return value


class ShopUpdateSchema(AppSchema):
    entity_id: int | None = Field(default=None, ge=0)
    shop_name: str | None = Field(default=None, min_length=1, max_length=100)
    platform: PlatformType | None = None
    shop_url: str | None = None
    status: int | None = Field(default=None, ge=0, le=1)

    @field_validator("entity_id", mode="before")
    @classmethod
    def _normalize_update_entity_id(cls, value):
        if value == "":
            return 0
        return value


class WarehouseCreateSchema(AppSchema):
    warehouse_code: str = Field(..., min_length=1, max_length=64)
    warehouse_name: str = Field(..., min_length=1, max_length=128)
    address: str = ""
    contact: str = ""
    phone: str = ""
    is_enable: int = Field(default=1, ge=0, le=1)
    remark: str = ""


class WarehouseUpdateSchema(AppSchema):
    warehouse_name: str | None = Field(default=None, min_length=1, max_length=128)
    address: str | None = None
    contact: str | None = None
    phone: str | None = None
    is_enable: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = None


class EmployeeCreateSchema(AppSchema):
    name: str = Field(..., min_length=1, max_length=50)
    gender: EmployeeGender
    id_card: str = Field(..., min_length=18, max_length=18)
    phone: str = Field(..., min_length=11, max_length=11)
    address: str = Field(..., min_length=1, max_length=255)
    status: int = Field(default=1, ge=0, le=1)

    @field_validator("id_card")
    @classmethod
    def _validate_id_card(cls, value: str) -> str:
        if not ID_CARD_PATTERN.match(value):
            raise ValueError("身份证号必须为18位（前17位为数字，末位可为数字或X）")
        return value.upper()

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str) -> str:
        if not PHONE_PATTERN.match(value):
            raise ValueError("手机号必须为11位有效手机号码")
        return value


class EmployeeUpdateSchema(AppSchema):
    """员工档案仅允许修改手机号和住址。"""

    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True, extra="forbid")

    phone: str | None = Field(default=None, min_length=11, max_length=11)
    address: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        if value is not None and not PHONE_PATTERN.match(value):
            raise ValueError("手机号必须为11位有效手机号码")
        return value


class EmployeeStatusUpdateSchema(AppSchema):
    """管理员设置员工在职(1)/离职(0)状态。"""

    status: Literal[0, 1]


class EmployeeShopChargeCreateSchema(AppSchema):
    employee_id: int
    shop_id: int
    start_date: date | None = None
    end_date: date | None = None
    is_valid: int = Field(default=1, ge=0, le=1)


class SysDictCreateSchema(AppSchema):
    dict_type: str = Field(..., min_length=1, max_length=50)
    dict_code: str = Field(..., min_length=1, max_length=50)
    dict_label: str = Field(..., min_length=1, max_length=100)
    dict_value: str = ""
    sort: int = 0
    remark: str = ""


class SysDictUpdateSchema(AppSchema):
    dict_label: str | None = Field(default=None, min_length=1, max_length=100)
    dict_value: str | None = None
    sort: int | None = None
    status: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = None
