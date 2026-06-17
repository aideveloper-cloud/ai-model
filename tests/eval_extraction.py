"""Eval: ความแม่นของ LLM ในการถอดคำถามไทย -> params (W5)

วัดเฉพาะชั้น "ถอดคำถาม" (ส่วนที่เปราะที่สุด เพราะ LLM ไม่ deterministic)
ใช้ตัดสินว่าโมเดล production (3B) พอไหม — ครอบคำพูดจริงที่หลากหลาย

รัน (ต้องเปิด Ollama): python -m tests.eval_extraction
"""
from __future__ import annotations

import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from config.settings import settings
from src.llm.ollama_client import OllamaClient
from src.pricing.estimator import PricingEstimator, build_price_book

XLSX = Path(r"C:\Users\aidev\Downloads\Gate_Price_List.xlsx")

# (query, expected items) — คำพูดจริงหลากหลาย: ทางการ/พูดเล่น, มี distractor, ทศนิยม,
# คำบอกจำนวนหลายแบบ, notation ผสม, โปรเจกต์หลายรายการ
CASES: list[tuple[str, list[dict]]] = [
    # --- พื้นฐาน ---
    ("บานเลื่อนเหล็ก สูง 2 เมตร กว้าง 4 รางคู่ รวมติดตั้ง 2 บาน",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 2, "width_m": 4, "rail": "double", "scope": "installed", "quantity": 2}]),
    ("ประตูเปิด-ปิดเหล็ก 2x3 จำนวน 4 บาน",
     [{"subcategory": "บานเปิด-ปิดเหล็ก", "height_m": 2, "width_m": 3, "scope": "bare", "quantity": 4}]),
    ("บานเลื่อน Modern สูง 1.5 กว้าง 4 รางเดี่ยว",
     [{"subcategory": "บานเลื่อน Modern", "height_m": 1.5, "width_m": 4, "rail": "single", "scope": "bare", "quantity": 1}]),
    # --- พูดแบบลูกค้าจริง + distractor ---
    ("ลูกค้าที่ระยองอยากได้ประตูบานเลื่อนเหล็ก สูง 2 เมตร กว้าง 6 เมตร แบบรางคู่ พร้อมติดตั้ง 1 บานครับ",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 2, "width_m": 6, "rail": "double", "scope": "installed", "quantity": 1}]),
    ("ขอราคาบานเลื่อน modern 1.5x5 รางเดี่ยวหน่อย เอา 3 บาน",
     [{"subcategory": "บานเลื่อน Modern", "height_m": 1.5, "width_m": 5, "rail": "single", "scope": "bare", "quantity": 3}]),
    ("ประตูเปิดปิดเหล็ก 2.5x3 เอา 2 ตัว",
     [{"subcategory": "บานเปิด-ปิดเหล็ก", "height_m": 2.5, "width_m": 3, "scope": "bare", "quantity": 2}]),
    # --- scope variations ---
    ("บานเลื่อนเหล็ก 1.5x6 รางคู่ เอาแค่บานไม่ต้องติดตั้ง",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.5, "width_m": 6, "rail": "double", "scope": "bare", "quantity": 1}]),
    ("บานเลื่อนเหล็ก สูง 2 กว้าง 5 รางเดี่ยว ติดตั้งด้วย",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 2, "width_m": 5, "rail": "single", "scope": "installed", "quantity": 1}]),
    # --- รั้ว / swing ---
    ("รั้ว Store สูง 1.9 กว้าง 1.5 เมตร 8 ชุด",
     [{"subcategory": "รั้ว Store", "height_m": 1.9, "width_m": 1.5, "scope": "bare", "quantity": 8}]),
    ("บานเปิด-ปิด Modern 2.5x2",
     [{"subcategory": "บานเปิด-ปิด Modern", "height_m": 2.5, "width_m": 2, "scope": "bare", "quantity": 1}]),
    ("ประตูงาน 7-11 ขนาด 1.5x1 จำนวน 5 บาน",
     [{"subcategory": "บานเปิด-ปิด งาน 7-11", "height_m": 1.5, "width_m": 1, "scope": "bare", "quantity": 5}]),
    # --- decimal/edge sizes ---
    ("บานเลื่อนเหล็ก 1.5x9.5 รางคู่ ติดตั้ง",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.5, "width_m": 9.5, "rail": "double", "scope": "installed", "quantity": 1}]),
    # --- multi-item ---
    ("บานเลื่อนเหล็ก 1.2x3 รางคู่ 1 บาน และรั้วชั่วคราว สูง 1.9 กว้าง 2 จำนวน 6",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 1.2, "width_m": 3, "rail": "double", "scope": "bare", "quantity": 1},
      {"subcategory": "รั้วชั่วคราว", "height_m": 1.9, "width_m": 2, "scope": "bare", "quantity": 6}]),
    ("โครงการนี้เอา บานเลื่อน Modern 2x4 รางคู่ติดตั้ง 2 บาน, ประตูเปิด-ปิดเหล็ก 1.5x2 จำนวน 3, รั้ว Store 1.9x1 อีก 10 ชุด",
     [{"subcategory": "บานเลื่อน Modern", "height_m": 2, "width_m": 4, "rail": "double", "scope": "installed", "quantity": 2},
      {"subcategory": "บานเปิด-ปิดเหล็ก", "height_m": 1.5, "width_m": 2, "scope": "bare", "quantity": 3},
      {"subcategory": "รั้ว Store", "height_m": 1.9, "width_m": 1, "scope": "bare", "quantity": 10}]),
    # --- ใช้คำว่า "บานเลื่อนเหล็ก" แบบสั้น/สลับลำดับมิติ ---
    ("เหล็กบานเลื่อน กว้าง 4 สูง 2 รางเดี่ยว ราคาบาน",
     [{"subcategory": "บานเลื่อนเหล็ก", "height_m": 2, "width_m": 4, "rail": "single", "scope": "bare", "quantity": 1}]),
]

FIELDS = ["subcategory", "height_m", "width_m", "rail", "scope", "quantity"]


def _norm(s) -> str:
    return "".join(str(s).split()).lower()


def _eq(a, b, field: str = "") -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-6
    # subcategory: เทียบแบบ normalized (เหมือนที่ engine resolve — เพี้ยนเว้นวรรคถือว่าผ่าน)
    if field == "subcategory":
        return _norm(a) == _norm(b)
    return str(a).strip() == str(b).strip()


def _match(expected: list[dict], got: list[dict]) -> list[tuple[dict, dict]]:
    """จับคู่ greedy ตาม subcategory แบบ normalized (กันลำดับสลับ/เพี้ยนเว้นวรรค)"""
    pool = list(got)
    pairs = []
    for exp in expected:
        best = None
        for g in pool:
            if _norm(g.get("subcategory", "")) == _norm(exp["subcategory"]):
                best = g
                break
        if best is not None:
            pool.remove(best)
        pairs.append((exp, best or {}))
    return pairs


def main() -> int:
    book = build_price_book(XLSX)
    llm = OllamaClient()
    est = PricingEstimator(book, llm=llm)

    print(f"Eval extraction — model: {settings.llm_model}  |  {len(CASES)} cases\n{'='*64}")
    total = correct = 0
    perfect = 0

    for query, expected in CASES:
        got = est._extract_items(query)
        cf = cc = 0
        for exp, g in _match(expected, got):
            for f in FIELDS:
                if f not in exp:
                    continue
                if f == "rail" and exp.get("rail") == "na":  # engine กำหนดเอง
                    continue
                cf += 1
                if f in g and _eq(g[f], exp[f], field=f):
                    cc += 1
        total += cf
        correct += cc
        ok = cc == cf and len(got) == len(expected)
        perfect += 1 if ok else 0
        print(f"{'✓' if ok else '✗'} [{cc}/{cf}] {query[:54]}")
        if not ok:
            print(f"    expected: {expected}")
            print(f"    got     : {got}")

    acc = 100 * correct / total if total else 0
    print(f"{'='*64}")
    print(f"field accuracy: {correct}/{total} = {acc:.1f}%  |  perfect cases: {perfect}/{len(CASES)}")
    verdict = "✅ 3B พอสำหรับ production" if acc >= 95 and perfect >= len(CASES) - 1 \
        else ("🟡 พอใช้ แต่มีจุดพลาด — พิจารณา 7B" if acc >= 85 else "🔴 ไม่พอ — ควรขยับ 7B")
    print(f"verdict: {verdict}")
    llm.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
