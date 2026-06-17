"""ทดสอบ Catalog โหลด master data ครบทุกหมวด/แหล่ง/price list

รัน: python -m tests.test_catalog
"""
from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.catalog.catalog import Catalog


def main() -> int:
    cat = Catalog.load()
    print(f"โหลดทั้งหมด {len(cat)} items\n")

    print("=== ตามหมวด (Item Group) ===")
    for g, n in cat.groups().items():
        print(f"  {g}: {n}")
    print("\n=== ตาม Price List ===")
    for pl, n in cat.price_lists().items():
        print(f"  {pl}: {n}")

    fails = []
    def check(cond, msg):
        print(f"  {'✓' if cond else '✗'} {msg}")
        if not cond:
            fails.append(msg)

    print("\n=== ตรวจราคาแยกหมวด/แหล่ง ===")
    # 1) ประตู: มี Standard Selling + Installed
    gates = cat.find(group="Gates")
    g0 = gates[0]
    check(len(gates) == 136, f"Gates = {len(gates)} (คาด 136)")
    check(g0.price("Standard Selling") is not None and g0.price("Installed") is not None,
          f"{g0.item_code}: Standard={g0.price('Standard Selling')}, Installed={g0.price('Installed')}")

    # 2) Panel: มี attribute H/W/Model
    panels = cat.find(group="Panels")
    p0 = panels[0]
    check(len(panels) == 871, f"Panels = {len(panels)} (คาด 871)")
    check("H" in p0.attrs and "W" in p0.attrs, f"{p0.item_code} attrs={p0.attrs}")

    # 3) เข็มเหล็ก: multi-channel price list
    steel = cat.find(source="steel")
    s0 = steel[0]
    check(len(steel) == 18, f"steel items = {len(steel)} (คาด 18)")
    check(s0.price("B2C") is not None, f"{s0.item_code}: B2C={s0.price('B2C')}, "
          f"Megahome={s0.price('Megahome')}, ThaiWatsadu={s0.price('Thai Watsadu')}")

    # 4) ค้นด้วยข้อความ + attribute
    by_text = cat.find(text="Swing Standard")
    check(len(by_text) > 0, f"ค้น 'Swing Standard' เจอ {len(by_text)} ตัว")
    by_attr = cat.find(group="Panels", attr_filters={"H": 0.9})
    check(len(by_attr) > 0, f"Panels H=0.9 เจอ {len(by_attr)} ตัว")

    print(f"\n{'✅ ผ่านทั้งหมด' if not fails else f'❌ fail {len(fails)}'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
