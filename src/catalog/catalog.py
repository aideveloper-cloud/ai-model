"""Unified Catalog — รวม Item + ราคาหลาย Price List จาก master data (ERPNext format)

แทนที่ gate-specific engine เดิม ด้วยโมเดลกลางแบบ ERPNext:
  Item (code, group, attrs จาก Description) + Prices (price_list -> rate)

แหล่งข้อมูล (data/raw/master/):
  kgf_items.csv + kgf_item_prices.csv      -> KGF master (Panels/Posts/Gates/Accessories/Logistics)
  steel_items.csv + steel_item_prices.csv  -> เข็มเหล็ก (price list B2C/Megahome/Thai Watsadu)

เรียกแยกตามหมวด/แหล่ง/price list ได้ (เผื่อดึงจาก ERPNext ไปใช้งานต่าง ๆ)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from config.settings import DATA_DIR

MASTER_DIR = DATA_DIR / "raw" / "master"
_KV = re.compile(r"([A-Za-z_]+)\s*=\s*([^;]+)")


@dataclass
class CatalogItem:
    item_code: str
    item_name: str
    item_group: str
    uom: str
    source: str                      # kgf | steel
    description: str = ""
    attrs: dict[str, str] = field(default_factory=dict)   # H, W, Model, Wire, ...
    prices: dict[str, float] = field(default_factory=dict)  # price_list -> rate

    def price(self, price_list: str | None = None) -> float | None:
        if not self.prices:
            return None
        if price_list:
            return self.prices.get(price_list)
        # default: Standard Selling ถ้ามี ไม่งั้นตัวแรก
        return self.prices.get("Standard Selling") or next(iter(self.prices.values()))


def _parse_attrs(desc: str) -> dict[str, str]:
    if not isinstance(desc, str):
        return {}
    return {k.strip(): v.strip() for k, v in _KV.findall(desc)}


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Catalog:
    def __init__(self, items: dict[str, CatalogItem]) -> None:
        self.items = items

    # ---- load ----
    @classmethod
    def load(cls, master_dir: Path | None = None) -> "Catalog":
        d = master_dir or MASTER_DIR
        items: dict[str, CatalogItem] = {}
        cls._load_source(items, d / "kgf_items.csv", d / "kgf_item_prices.csv", "kgf")
        cls._load_source(items, d / "steel_items.csv", d / "steel_item_prices.csv", "steel")
        return cls(items)

    @staticmethod
    def _load_source(items: dict[str, CatalogItem], items_csv: Path,
                     prices_csv: Path, source: str) -> None:
        idf = pd.read_csv(items_csv)
        pdf = pd.read_csv(prices_csv)
        for _, r in idf.iterrows():
            code = str(r["Item Code"]).strip()
            desc = str(r.get("Description", "") or "")
            items[code] = CatalogItem(
                item_code=code,
                item_name=str(r.get("Item Name", "")).strip(),
                item_group=str(r.get("Item Group", "")).strip(),
                uom=str(r.get("Default Unit of Measure", "")).strip(),
                source=source,
                description=desc,
                attrs=_parse_attrs(desc),
            )
        for _, r in pdf.iterrows():
            code = str(r["Item Code"]).strip()
            it = items.get(code)
            rate = _num(r.get("Price List Rate"))
            if it is not None and rate is not None:
                it.prices[str(r["Price List"]).strip()] = rate

    # ---- query (เรียกแยกตามหมวด/แหล่ง/price list) ----
    def get(self, item_code: str) -> CatalogItem | None:
        return self.items.get(item_code)

    def groups(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for it in self.items.values():
            out[it.item_group] = out.get(it.item_group, 0) + 1
        return dict(sorted(out.items()))

    def price_lists(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for it in self.items.values():
            for pl in it.prices:
                out[pl] = out.get(pl, 0) + 1
        return dict(sorted(out.items()))

    def find(
        self,
        *,
        group: str | None = None,
        source: str | None = None,
        attr_filters: dict[str, float] | None = None,
        text: str | None = None,
    ) -> list[CatalogItem]:
        """ค้น item ตามหมวด/แหล่ง/attribute(H,W,...)/ข้อความในชื่อ"""
        out = list(self.items.values())
        if group:
            out = [i for i in out if i.item_group == group]
        if source:
            out = [i for i in out if i.source == source]
        if text:
            t = text.lower()
            out = [i for i in out if t in i.item_name.lower() or t in i.item_code.lower()]
        if attr_filters:
            for k, v in attr_filters.items():
                out = [i for i in out if _num(i.attrs.get(k)) == v]
        return out

    def __len__(self) -> int:
        return len(self.items)
