"""CLI เรียกใช้ Analysis engine (W7)

ใช้งาน:
    python main.py "สรุปสินค้า BU5 ที่ต้นทุนสูงสุด 5 อันดับ"
    python main.py --bu BU5 "สินค้าตัวไหนเสี่ยงราคาผันผวน"
"""
from __future__ import annotations

import argparse
import json
import sys

# Windows console ใช้ cp1252 เป็น default — บังคับ UTF-8 เพื่อพิมพ์ภาษาไทยได้
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from src.analysis.analyst import build_analyst


def main() -> int:
    parser = argparse.ArgumentParser(description="KGF AI Analyst (W7)")
    parser.add_argument("question", help="คำถามเชิงวิเคราะห์")
    parser.add_argument("--bu", default=None, help="จำกัด Business Unit (เช่น BU5)")
    parser.add_argument("--json", action="store_true", help="พิมพ์ JSON ดิบ")
    args = parser.parse_args()

    analyst, llm, store = build_analyst()
    try:
        result = analyst.analyze(args.question, business_unit=args.bu)
    finally:
        llm.close()
        store.close()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    # สรุปแบบอ่านง่าย
    print(f"\n  BU: {result['kgf_business_unit']}  |  "
          f"confidence: {result['kgf_ai_confidence']:.2f}  |  "
          f"status: {result['status']}")
    print(f"\n{result['summary']}\n")
    for i, f in enumerate(result.get("findings", []), 1):
        metric = f.get("metric")
        metric_str = f"  [{metric}]" if metric is not None else ""
        print(f"  {i}. {f['point']}{metric_str}")
        print(f"     └ อ้างอิง: {f['evidence']} (conf {f['confidence']:.2f})")
    if result.get("caveats"):
        print("\n  ข้อจำกัด:")
        for c in result["caveats"]:
            print(f"   - {c}")
    print(f"\n  sources: {', '.join(result.get('sources', [])) or '(none)'}")

    if result["status"] != "ok":
        print("\n  ⚠ ต้องให้คนตรวจสอบก่อน (Human-in-the-Loop)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
