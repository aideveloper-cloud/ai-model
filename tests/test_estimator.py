"""ทดสอบ W6 Pricing Estimator (deterministic path) + ตรวจ output ตาม schema

รัน: python -m tests.test_estimator
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import jsonschema

from config.settings import SCHEMAS_DIR
from src.pricing.estimator import PricingEstimator, build_price_book, new_pricing_run_id

XLSX = Path(r"C:\Users\aidev\Downloads\Gate_Price_List.xlsx")
_SCHEMA = json.loads((SCHEMAS_DIR / "pricing_output.schema.json").read_text(encoding="utf-8"))
RUN_ID = new_pricing_run_id("20260604")


def _estimator() -> PricingEstimator:
    return PricingEstimator(build_price_book(XLSX))


def test_run_id_format() -> None:
    assert RUN_ID.startswith("PR-20260604-") and len(RUN_ID) == 20, RUN_ID
    print(f"  [run_id] {RUN_ID}")


def test_single_item_exact() -> None:
    est = _estimator()
    out = est.estimate_project(
        [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.2, "width_m": 3,
          "rail": "double", "scope": "installed", "quantity": 1}], RUN_ID)
    jsonschema.validate(out, _SCHEMA)
    li = out["line_items"][0]
    assert li["unit_price"] == 37000 and out["grand_total"] == 37000, out
    assert out["status"] == "exact" and out["needs_human_review"] is False
    print(f"  [single] 1.2x3 รางคู่ ติดตั้ง = {out['grand_total']:,} | status={out['status']}")


def test_project_multi_item() -> None:
    est = _estimator()
    # โครงการ: 2 บานเลื่อนเหล็ก 2x4 รางคู่ติดตั้ง + 3 ประตูเปิด-ปิดเหล็ก 1.2x3
    out = est.estimate_project([
        {"subcategory": "บานเลื่อนเหล็ก", "height_m": 2, "width_m": 4,
         "rail": "double", "scope": "installed", "quantity": 2},
        {"subcategory": "บานเปิด-ปิดเหล็ก", "height_m": 1.2, "width_m": 3,
         "rail": "na", "scope": "bare", "quantity": 3},
    ], RUN_ID)
    jsonschema.validate(out, _SCHEMA)
    # 2x4 รางคู่ติดตั้ง = 45000 -> x2 = 90000 ; เปิด-ปิด 1.2x3 = 8900 -> x3 = 26700
    assert out["line_items"][0]["line_total"] == 90000, out["line_items"][0]
    assert out["line_items"][1]["line_total"] == 26700, out["line_items"][1]
    assert out["grand_total"] == 116700, out
    print(f"  [project] รวม {out['grand_total']:,} บาท ({len(out['line_items'])} รายการ) | {out['summary']}")


def test_interpolated_flags_review() -> None:
    est = _estimator()
    out = est.estimate_project(
        [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.2, "width_m": 3.5,
          "rail": "single", "scope": "bare", "quantity": 1}], RUN_ID)
    jsonschema.validate(out, _SCHEMA)
    assert out["status"] == "interpolated"
    assert out["needs_human_review"] is True, "ราคาประเมินต้องให้คนตรวจ"
    print(f"  [interp] 1.2x3.5 ≈ {out['line_items'][0]['unit_price']:,} -> needs_review ✓")


def test_out_of_range_breaks_total() -> None:
    est = _estimator()
    out = est.estimate_project(
        [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.2, "width_m": 3, "quantity": 1},
         {"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.2, "width_m": 99, "quantity": 1}], RUN_ID)
    jsonschema.validate(out, _SCHEMA)
    assert out["grand_total"] is None, "มีรายการประเมินไม่ได้ -> grand_total ต้องเป็น null"
    assert out["needs_human_review"] is True and out["status"] == "needs_review"
    print(f"  [guard] มีรายการ out_of_range -> grand_total=None, needs_review ✓")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    print(f"รัน {len(tests)} เทสต์ (estimator + schema):\n")
    failed = 0
    for t in tests:
        try:
            t()
        except (AssertionError, jsonschema.ValidationError) as e:
            print(f"  ✗ FAIL {t.__name__}: {e}")
            failed += 1
    print(f"\n{'✅ ผ่านทั้งหมด' if not failed else f'❌ fail {failed}'} ({len(tests)-failed}/{len(tests)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
