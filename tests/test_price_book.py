"""ทดสอบ Deterministic Price Engine บนข้อมูลราคาจริง (ไม่ต้องใช้ Ollama/Postgres)

รัน: python -m tests.test_price_book  (หรือ pytest tests/)
"""
from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from pathlib import Path

from src.ingest.gate_price_loader import load_gate_price_list
from src.pricing.price_book import PriceBook

XLSX = Path(r"C:\Users\aidev\Downloads\Gate_Price_List.xlsx")


def _book() -> PriceBook:
    return PriceBook.from_records(load_gate_price_list(XLSX))


def test_exact_lookup() -> None:
    book = _book()
    # บานเลื่อนเหล็ก สูง 1.2 × กว้าง 3, รางเดี่ยว ราคาบาน = 18000 (จากไฟล์)
    e = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=3,
                      rail="single", scope="bare")
    assert e.status == "exact", e
    assert e.price == 18000, e
    assert e.confidence >= 0.9
    print(f"  [exact] 1.2x3 รางเดี่ยว บาน = {e.price:,} (per sqm {e.details['price_per_sqm']})")


def test_double_rail_installed() -> None:
    book = _book()
    # บานเลื่อนเหล็ก สูง 1.2 × กว้าง 3, รางคู่ รวมติดตั้ง = 37000
    e = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=3,
                      rail="double", scope="installed")
    assert e.status == "exact" and e.price == 37000, e
    print(f"  [exact] 1.2x3 รางคู่ รวมติดตั้ง = {e.price:,}")


def test_installation_cost() -> None:
    book = _book()
    # ค่าติดตั้ง รางเดี่ยว 1.2x3 = 29000 - 18000 = 11000
    e = book.installation_cost(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=3, rail="single")
    assert e.price == 11000, e
    assert e.details == {"bare": 18000, "installed": 29000}
    print(f"  [install] ค่าติดตั้ง 1.2x3 รางเดี่ยว = {e.price:,}")


def test_interpolation() -> None:
    book = _book()
    # กว้าง 3.5 (ไม่มีในตาราง) ระหว่าง 3 (18000) และ 4 (19600) -> ~18800
    e = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=3.5,
                      rail="single", scope="bare")
    assert e.status == "interpolated", e
    assert 18000 < e.price < 19600, e
    assert e.price == 18800, e
    assert len(e.basis) == 2
    print(f"  [interp] 1.2x3.5 รางเดี่ยว บาน ≈ {e.price:,} (จาก {e.basis})")


def test_out_of_range_refuses() -> None:
    book = _book()
    # กว้าง 99 เกินช่วง -> ต้องไม่เดา
    e = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=99,
                      rail="single", scope="bare")
    assert e.status == "out_of_range" and e.price is None, e
    print(f"  [guard] 1.2x99 -> {e.status} (ปฏิเสธการเดา) ✓")


def test_unknown_height_refuses() -> None:
    book = _book()
    e = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=9.9, width_m=3,
                      rail="single", scope="bare")
    assert e.status == "insufficient" and e.price is None, e
    print(f"  [guard] สูง 9.9 (ไม่มี) -> {e.status} ✓")


def test_swing_single_price() -> None:
    book = _book()
    # ประตูเปิด-ปิดเหล็ก 1.2x1 = 5100
    e = book.estimate(subcategory="บานเปิด-ปิดเหล็ก", height_m=1.2, width_m=1,
                      rail="na", scope="bare")
    assert e.status == "exact" and e.price == 5100, e
    print(f"  [swing] เปิด-ปิดเหล็ก 1.2x1 = {e.price:,}")


def test_steel_vs_modern_comparison() -> None:
    book = _book()
    # เทียบ Steel vs Modern บานเลื่อน 1.2x3 รางเดี่ยว บาน
    steel = book.estimate(subcategory="บานเลื่อนเหล็ก", height_m=1.2, width_m=3,
                          rail="single", scope="bare")
    modern = book.estimate(subcategory="บานเลื่อน Modern", height_m=1.2, width_m=3,
                           rail="single", scope="bare")
    assert steel.price == 18000 and modern.price == 21600, (steel, modern)
    diff = modern.price - steel.price
    print(f"  [compare] Modern แพงกว่า Steel {diff:,} บาท ({diff/steel.price*100:.0f}%)")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    print(f"รัน {len(tests)} เทสต์บนข้อมูลราคาจริง:\n")
    failed = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            print(f"  ✗ FAIL {t.__name__}: {e}")
            failed += 1
    print(f"\n{'✅ ผ่านทั้งหมด' if not failed else f'❌ fail {failed}'} ({len(tests)-failed}/{len(tests)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
