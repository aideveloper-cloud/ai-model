"""Parser สำหรับ price list ประตู/รั้ว (Gate_Price_List.xlsx) ของ KGF

ไฟล์เป็น "ตารางราคามนุษย์อ่าน": มีแถวหัวเรื่อง, แถวหมวดคั่น, และหลายชั้นราคา
ตัว parser นี้แปลงเป็น SkuRecord มาตรฐาน เพื่อเข้าคลังความรู้ตัวเดียวกับ generic loader

โครงสร้างที่รองรับ:
  ชีต "บานเลื่อน Sliding" : # | ขนาด | รางเดี่ยว(ราคาบาน, รวมติดตั้ง) | รางคู่(ราคาบาน, รวมติดตั้ง)
  ชีต "เปิด-ปิด & รั้ว Swing" : # | ขนาด/รุ่น | ราคาบาน
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from src.ingest.sku_loader import SkuRecord

# ประตู/รั้ว ทั้งหมดอยู่สาย Construction
DEFAULT_BU = "BU5"

_DATE_RE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _find_update_date(df: pd.DataFrame) -> str | None:
    """หา 'ปรับปรุง dd/mm/yyyy' จากแถวหัวเรื่อง"""
    for i in range(min(3, len(df))):
        cell = df.iat[i, 0]
        if isinstance(cell, str):
            m = _DATE_RE.search(cell)
            if m:
                return m.group(1)
    return None


def _to_int(v: object) -> int | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return None


def _parse_dims(size_text: str) -> dict[str, float]:
    """ดึงความสูง/กว้างจากข้อความขนาด (best-effort)

    รองรับ: 'สูง 1.2 เมตร × กว้าง 3', 'ประตู 1.2×1', 'สูง 1.9 × กว้าง 2ม.'
    """
    dims: dict[str, float] = {}
    # กรณีระบุ สูง...กว้าง ชัดเจน
    m_h = re.search(r"สูง\s*([\d.]+)", size_text)
    m_w = re.search(r"กว้าง\s*([\d.]+)", size_text)
    if m_h:
        dims["height_m"] = float(m_h.group(1))
    if m_w:
        dims["width_m"] = float(m_w.group(1))
    if dims:
        return dims
    # กรณี 'A×B' (เช่น ประตู 1.2×3) -> สูง × กว้าง
    nums = _NUM_RE.findall(size_text)
    if len(nums) >= 2:
        dims["height_m"] = float(nums[0])
        dims["width_m"] = float(nums[1])
    elif len(nums) == 1:
        dims["height_m"] = float(nums[0])
    return dims


def _classify(sheet_name: str, section: str) -> tuple[str, str, str, str]:
    """คืน (gate_type, category_th, type_code, section_th)"""
    section_th = section.split("/")[-1].strip() if "/" in section else section.strip()
    if "บานเลื่อน" in sheet_name or "Sliding" in sheet_name:
        return "sliding", "ประตูบานเลื่อน", "SLD", section_th
    # ชีตเปิด-ปิด & รั้ว — แยกประตูกับรั้ว
    if "Fence" in section or "รั้ว" in section:
        return "fence", "รั้ว", "FNC", section_th
    return "swing", "ประตูเปิด-ปิด", "SWG", section_th


def _parse_sheet(
    df: pd.DataFrame, sheet_name: str, counters: dict[str, int]
) -> list[SkuRecord]:
    records: list[SkuRecord] = []
    update_date = _find_update_date(df)

    # หาแถว header (คอลัมน์แรก == '#')
    header_idx = None
    for i in range(len(df)):
        if str(df.iat[i, 0]).strip() == "#":
            header_idx = i
            break
    if header_idx is None:
        raise ValueError(f"ไม่พบแถว header ('#') ในชีต {sheet_name!r}")

    is_sliding = "Sliding" in sheet_name or "บานเลื่อน" in sheet_name
    current_section = ""

    for i in range(header_idx + 1, len(df)):
        c0 = df.iat[i, 0]
        c1 = df.iat[i, 1] if df.shape[1] > 1 else None

        if c0 is None or (isinstance(c0, float) and pd.isna(c0)):
            continue

        no = _to_int(c0)
        # แถวหมวดคั่น: คอลัมน์แรกเป็นข้อความ, คอลัมน์ขนาดว่าง
        if no is None and (c1 is None or (isinstance(c1, float) and pd.isna(c1))):
            current_section = str(c0).strip()
            continue
        if no is None:
            continue  # ข้ามแถวแปลก ๆ

        size_text = str(c1).strip()
        gate_type, category_th, type_code, section_th = _classify(sheet_name, current_section)
        counters[type_code] = counters.get(type_code, 0) + 1
        sku_code = f"KGF-{type_code}-{counters[type_code]:03d}"

        fields: dict[str, object] = {
            "ประเภท": section_th,
            "หมวด": category_th,
            "gate_type": gate_type,
            "ขนาด": size_text,
        }
        fields.update(_parse_dims(size_text))

        if is_sliding:
            fields["ราคาบาน_รางเดี่ยว"] = _to_int(df.iat[i, 2])
            fields["ราคารวมติดตั้ง_รางเดี่ยว"] = _to_int(df.iat[i, 3])
            fields["ราคาบาน_รางคู่"] = _to_int(df.iat[i, 4])
            fields["ราคารวมติดตั้ง_รางคู่"] = _to_int(df.iat[i, 5])
        else:
            fields["ราคาบาน"] = _to_int(df.iat[i, 2])

        if update_date:
            fields["อัปเดตราคา"] = update_date
        fields["source"] = f"{sheet_name}#{no}"

        records.append(
            SkuRecord(
                sku_code=sku_code,
                name=f"{section_th} {size_text}".strip(),
                business_unit=DEFAULT_BU,
                fields={k: v for k, v in fields.items() if v is not None},
            )
        )
    return records


def load_gate_price_list(path: str | Path) -> list[SkuRecord]:
    xl = pd.ExcelFile(path)
    counters: dict[str, int] = {}
    records: list[SkuRecord] = []
    for sheet in xl.sheet_names:
        df = xl.parse(sheet, header=None)
        records.extend(_parse_sheet(df, sheet, counters))
    return records
