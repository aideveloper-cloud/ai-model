"""Demo ตัว W5 Pricing Model ผ่าน HTTP service จริง (LLM ถอดคำถามไทย)

ใช้โชว์: python demo.py   (service ต้องรันอยู่ที่ BASE)
"""
from __future__ import annotations

import sys
import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
LINE = "─" * 66


def _print_result(r: dict) -> None:
    res = r.get("result", r)
    print(f"  run_id: {res['kgf_pricing_run_id']}  ·  by: {res['kgf_agent_source']}")
    print(f"  BU: {res['kgf_business_unit']}  ·  confidence: {res['kgf_ai_confidence']:.2f}  ·  สถานะ: {res['status']}")
    for i, li in enumerate(res["line_items"], 1):
        up = f"{li['unit_price']:,}" if li["unit_price"] is not None else "—"
        lt = f"{li['line_total']:,}" if li["line_total"] is not None else "ประเมินไม่ได้"
        print(f"   {i}. {li['subcategory']} {li['height_m']}×{li['width_m']} "
              f"[{li['rail']}/{li['scope']}] ×{li['quantity']}  →  หน่วยละ {up}  รวม {lt}")
        if li.get("basis"):
            print(f"      อ้างอิงราคา: {', '.join(li['basis'])}")
        for c in li.get("caveats", []):
            print(f"      ⚠ {c}")
    if res.get("grand_total") is not None:
        print(f"  💰 รวมทั้งสิ้น: {res['grand_total']:,} บาท")
    if res.get("needs_human_review"):
        print("  ✋ ต้องให้คนอนุมัติก่อนเสนอลูกค้า (Human-in-the-Loop)")


def ask(title: str, query: str, endpoint: str = "/w5/price") -> dict:
    print(f"\n{LINE}\n▶ {title}\n  คำถาม: \"{query}\"\n")
    r = httpx.post(BASE + endpoint, json={"query": query}, timeout=120).json()
    _print_result(r)
    return r


def main() -> int:
    h = httpx.get(BASE + "/health", timeout=10).json()
    print(f"KGF W5 Pricing Model — DEMO   (SKU โหลดแล้ว {h['skus_loaded']} รายการ)")

    # 1) ราคาตรงจากตาราง
    ask("คิดราคาแบบตรงตามตาราง",
        "บานเลื่อนเหล็ก สูง 2 เมตร กว้าง 4 เมตร รางคู่ รวมติดตั้ง 2 บาน")

    # 2) ขนาดที่ไม่มีในตาราง -> ประเมิน + flag ให้คนตรวจ
    ask("ขนาดที่ไม่มีในตาราง → ประเมินอัจฉริยะ + เตือนให้ตรวจ",
        "บานเลื่อนเหล็ก สูง 1.2 กว้าง 3.5 รางเดี่ยว")

    # 3) นอกช่วงข้อมูล -> ปฏิเสธการเดา (กัน hallucination)
    ask("ขนาดเกินช่วงข้อมูล → ปฏิเสธการเดา (กัน AI มั่ว)",
        "บานเลื่อนเหล็ก สูง 1.2 กว้าง 20 รางเดี่ยว")

    # 4) คิดราคาทั้งโปรเจกต์ (หลายรายการในประโยคเดียว)
    ask("คิดราคาทั้งโปรเจกต์จากประโยคเดียว",
        "โครงการนี้เอา บานเลื่อน Modern 2x4 รางคู่ติดตั้ง 2 บาน, "
        "ประตูเปิด-ปิดเหล็ก 1.5x2 จำนวน 3, รั้ว Store 1.9x1 อีก 10 ชุด")

    # 5) Human-in-the-Loop เต็มวงจร
    print(f"\n{LINE}\n▶ วงจรอนุมัติ (Human-in-the-Loop)\n")
    q = httpx.post(BASE + "/w5/quotation",
                   json={"query": "บานเลื่อนเหล็ก สูง 2.5 กว้าง 6 รางคู่ รวมติดตั้ง 1 บาน"},
                   timeout=120).json()
    sid = q["staging_id"]
    print(f"  1) สร้างใบเสนอราคา → ลงตารางพัก staging_id={sid} (สถานะ: {q['status']})")
    _print_result(q)
    ap = httpx.post(f"{BASE}/w5/staging/{sid}/approve",
                    json={"decided_by": "bright@kgf.co.th"}, timeout=10).json()
    print(f"\n  2) ผู้จัดการกดอนุมัติ → สถานะ: {ap['status']} โดย {ap['decided_by']}")
    print("     (พร้อมส่งต่อให้ระบบเขียนเป็น Quotation ใน ERPNext)")

    print(f"\n{LINE}\n✅ จบ demo — ทุกผลลัพธ์ตัวเลขมาจาก Price Engine, LLM แค่เข้าใจคำถาม (กัน hallucination)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
