"""อ่านไฟล์ SKU จริง (CSV/JSON) แล้วแปลงเป็นเรคคอร์ดมาตรฐาน

รองรับชื่อคอลัมน์ที่หลากหลายผ่าน COLUMN_ALIASES — ปรับให้ตรงไฟล์จริงของ KGF ได้
ดู Data Dictionary ที่ docs/data_dictionary.md
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

# map: field มาตรฐาน -> ชื่อคอลัมน์ที่ยอมรับในไฟล์จริง (เพิ่มได้ตามไฟล์ KGF)
COLUMN_ALIASES: dict[str, list[str]] = {
    "sku_code": ["sku_code", "sku", "item_code", "รหัสสินค้า"],
    "name": ["name", "item_name", "name_th", "ชื่อสินค้า"],
    "business_unit": ["business_unit", "bu", "kgf_business_unit", "หน่วยธุรกิจ"],
    "category": ["category", "group", "หมวด"],
    "unit": ["unit", "uom", "หน่วยนับ"],
    "standard_cost": ["standard_cost", "cost", "ต้นทุน"],
    "list_price": ["list_price", "price", "ราคาขาย", "ราคากลาง"],
    "supplier": ["supplier", "vendor", "คู่ค้า"],
    "spec": ["spec", "specification", "description", "รายละเอียด"],
}

REQUIRED = ["sku_code", "name", "business_unit"]


@dataclass
class SkuRecord:
    sku_code: str
    name: str
    business_unit: str
    fields: dict[str, Any] = field(default_factory=dict)

    def to_content(self) -> str:
        """ข้อความที่จะถูก embed เป็นบริบท RAG — รวม field สำคัญให้ค้นเจอ"""
        lines = [f"SKU: {self.sku_code}", f"ชื่อ: {self.name}", f"BU: {self.business_unit}"]
        for k, v in self.fields.items():
            if v is not None and str(v).strip():
                lines.append(f"{k}: {v}")
        return "\n".join(lines)

    def to_metadata(self) -> dict[str, Any]:
        return {"name": self.name, **self.fields}


def _resolve_columns(df: pd.DataFrame) -> dict[str, str]:
    """หา mapping จาก field มาตรฐาน -> ชื่อคอลัมน์จริงในไฟล์"""
    lower = {c.lower().strip(): c for c in df.columns}
    resolved: dict[str, str] = {}
    for std, aliases in COLUMN_ALIASES.items():
        for a in aliases:
            if a.lower() in lower:
                resolved[std] = lower[a.lower()]
                break
    missing = [c for c in REQUIRED if c not in resolved]
    if missing:
        raise ValueError(
            f"ไฟล์ขาดคอลัมน์บังคับ: {missing}. "
            f"พบคอลัมน์: {list(df.columns)}. "
            f"เพิ่ม alias ใน COLUMN_ALIASES หรือเปลี่ยนหัวคอลัมน์ไฟล์"
        )
    return resolved


def load_skus(path: str | Path) -> list[SkuRecord]:
    path = Path(path)
    if path.suffix.lower() == ".json":
        df = pd.read_json(path)
    else:
        df = pd.read_csv(path)

    colmap = _resolve_columns(df)
    records: list[SkuRecord] = []
    for _, row in df.iterrows():
        std = {k: row[src] for k, src in colmap.items()}
        extra = {
            k: std[k]
            for k in ("category", "unit", "standard_cost", "list_price", "supplier", "spec")
            if k in std
        }
        records.append(
            SkuRecord(
                sku_code=str(std["sku_code"]).strip(),
                name=str(std["name"]).strip(),
                business_unit=str(std["business_unit"]).strip().upper(),
                fields=extra,
            )
        )
    return records
