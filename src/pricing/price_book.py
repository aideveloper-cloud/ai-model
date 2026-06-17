"""Deterministic Price Engine (W6) — แหล่งความจริงของ "ตัวเลขราคา"

หลักการ: ทุกตัวเลขราคามาจากที่นี่ (lookup/คำนวณตรง) ไม่ใช่จาก LLM
เพื่อกัน hallucination เรื่องเลข — LLM มีหน้าที่แค่เข้าใจคำถาม + อธิบายผล

รองรับ:
  - lookup ราคาตรง (exact) ตาม ประเภท + ขนาด + ราง + รวม/ไม่รวมติดตั้ง
  - ประเมินราคาขนาดที่ไม่มีในตาราง ด้วย linear interpolation ตามความกว้าง
    (เฉพาะในช่วงที่มีข้อมูลคร่อม — นอกช่วงจะปฏิเสธ ไม่เดา)
  - ต้นทุนค่าติดตั้ง (installed - bare), ราคาต่อ ตร.ม., เปรียบเทียบรุ่น
"""
from __future__ import annotations

from dataclasses import dataclass, field

from src.ingest.sku_loader import SkuRecord

# map ชื่อ field ภาษาไทย -> (rail, scope)
_PRICE_FIELD_MAP: dict[str, tuple[str, str]] = {
    "ราคาบาน_รางเดี่ยว": ("single", "bare"),
    "ราคารวมติดตั้ง_รางเดี่ยว": ("single", "installed"),
    "ราคาบาน_รางคู่": ("double", "bare"),
    "ราคารวมติดตั้ง_รางคู่": ("double", "installed"),
    "ราคาบาน": ("na", "bare"),
}


@dataclass(frozen=True)
class Variant:
    sku_code: str
    gate_type: str          # sliding | swing | fence
    subcategory: str        # เช่น บานเลื่อนเหล็ก, บานเลื่อน Modern
    height_m: float | None
    width_m: float | None
    size_text: str
    source: str
    prices: dict[tuple[str, str], int]  # (rail, scope) -> ราคา

    def price(self, rail: str, scope: str) -> int | None:
        if (rail, scope) in self.prices:
            return self.prices[(rail, scope)]
        # swing/fence ไม่มีราง — เก็บเป็น 'na'
        if ("na", scope) in self.prices:
            return self.prices[("na", scope)]
        return None


@dataclass
class Estimate:
    status: str             # exact | interpolated | ambiguous | out_of_range | insufficient
    price: int | None
    rail: str
    scope: str
    subcategory: str
    height_m: float | None
    width_m: float | None
    method: str
    confidence: float
    basis: list[str] = field(default_factory=list)   # sku_code ที่ใช้คำนวณ
    caveats: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


class PriceBook:
    def __init__(self, variants: list[Variant]) -> None:
        self.variants = variants

    @classmethod
    def from_records(cls, records: list[SkuRecord]) -> "PriceBook":
        variants: list[Variant] = []
        for r in records:
            prices: dict[tuple[str, str], int] = {}
            for fkey, key in _PRICE_FIELD_MAP.items():
                v = r.fields.get(fkey)
                if v is not None and v != "":
                    prices[key] = int(v)
            variants.append(
                Variant(
                    sku_code=r.sku_code,
                    gate_type=str(r.fields.get("gate_type", "")),
                    subcategory=str(r.fields.get("ประเภท", "")),
                    height_m=_as_float(r.fields.get("height_m")),
                    width_m=_as_float(r.fields.get("width_m")),
                    size_text=str(r.fields.get("ขนาด", "")),
                    source=str(r.fields.get("source", "")),
                    prices=prices,
                )
            )
        return cls(variants)

    # ---- helpers ----
    def subcategories(self) -> list[str]:
        return sorted({v.subcategory for v in self.variants if v.subcategory})

    @staticmethod
    def _norm(s: object) -> str:
        return "".join(str(s).split()).lower()

    def resolve_subcategory(self, sub: str | None) -> str | None:
        """จับ subcategory ที่ LLM คืนมา (อาจเพี้ยนเว้นวรรค/ตัวพิมพ์) ให้ตรง canonical
        คืน None ถ้าหาไม่เจอ (ปล่อยให้เป็น insufficient)"""
        if not sub:
            return None
        subs = self.subcategories()
        if sub in subs:
            return sub
        n = self._norm(sub)
        for s in subs:
            if self._norm(s) == n:
                return s
        return None

    def _filter(self, *, gate_type: str | None, subcategory: str | None) -> list[Variant]:
        out = self.variants
        if subcategory:
            out = [v for v in out if v.subcategory == subcategory]
        elif gate_type:
            out = [v for v in out if v.gate_type == gate_type]
        return out

    # ---- core: ประเมินราคา ----
    def estimate(
        self,
        *,
        width_m: float,
        height_m: float,
        subcategory: str | None = None,
        gate_type: str | None = None,
        rail: str = "single",
        scope: str = "bare",
    ) -> Estimate:
        # normalize subcategory ที่ LLM คืนมาให้ตรง canonical ก่อน (กันเพี้ยนเว้นวรรค)
        if subcategory:
            subcategory = self.resolve_subcategory(subcategory) or subcategory
        pool = self._filter(gate_type=gate_type, subcategory=subcategory)
        sub_label = subcategory or gate_type or "?"
        if not pool:
            return Estimate(
                status="insufficient", price=None, rail=rail, scope=scope,
                subcategory=sub_label, height_m=height_m, width_m=width_m,
                method="ไม่พบประเภท/หมวดที่ระบุในคลังราคา", confidence=0.0,
                caveats=[f"ไม่มีข้อมูลสำหรับ '{sub_label}'"],
            )

        # rail มีความหมายเฉพาะ "บานเลื่อน" — swing/fence บังคับเป็น na แบบ deterministic
        # (ไม่พึ่ง LLM ที่มักเดา rail ผิดสำหรับประตูที่ไม่มีราง)
        is_sliding = any(
            ("single", "bare") in v.prices or ("double", "bare") in v.prices for v in pool
        )
        if not is_sliding:
            rail = "na"

        # 1) exact match (ประเภท + สูง + กว้าง)
        exact = [
            v for v in pool
            if v.height_m == height_m and v.width_m == width_m and v.price(rail, scope) is not None
        ]
        if len(exact) == 1:
            p = exact[0].price(rail, scope)
            return Estimate(
                status="exact", price=p, rail=rail, scope=scope, subcategory=exact[0].subcategory,
                height_m=height_m, width_m=width_m, method="ตรงตามตารางราคา",
                confidence=0.95, basis=[exact[0].sku_code],
                details={"price_per_sqm": _per_sqm(p, height_m, width_m)},
            )
        if len(exact) > 1:
            prices = {v.sku_code: v.price(rail, scope) for v in exact}
            lo, hi = min(prices.values()), max(prices.values())
            return Estimate(
                status="ambiguous", price=None, rail=rail, scope=scope,
                subcategory=exact[0].subcategory, height_m=height_m, width_m=width_m,
                method="พบหลายราคาในขนาดเดียวกัน (สเปกต่างกัน)", confidence=0.5,
                basis=list(prices), caveats=["ขนาดนี้มีหลายราคา ต้องระบุสเปกเพิ่ม (เช่น ความหนาเหล็ก)"],
                details={"prices": prices, "range": [lo, hi]},
            )

        # 2) interpolate ตามความกว้าง ภายในความสูงเดียวกัน
        same_h = sorted(
            [v for v in pool if v.height_m == height_m and v.price(rail, scope) is not None],
            key=lambda v: v.width_m or 0,
        )
        if not same_h:
            heights = sorted({v.height_m for v in pool if v.height_m is not None})
            return Estimate(
                status="insufficient", price=None, rail=rail, scope=scope, subcategory=sub_label,
                height_m=height_m, width_m=width_m,
                method="ไม่มีข้อมูลความสูงนี้", confidence=0.2,
                caveats=[f"ไม่มีความสูง {height_m} ม. ในคลัง (มี: {heights})"],
            )

        lower = [v for v in same_h if (v.width_m or 0) < width_m]
        upper = [v for v in same_h if (v.width_m or 0) > width_m]
        if lower and upper:
            lo_v, hi_v = lower[-1], upper[0]
            lo_p, hi_p = lo_v.price(rail, scope), hi_v.price(rail, scope)
            frac = (width_m - lo_v.width_m) / (hi_v.width_m - lo_v.width_m)
            est = round(lo_p + (hi_p - lo_p) * frac)
            return Estimate(
                status="interpolated", price=est, rail=rail, scope=scope,
                subcategory=lo_v.subcategory, height_m=height_m, width_m=width_m,
                method=f"ประมาณค่าเชิงเส้นตามความกว้าง ระหว่าง {lo_v.width_m}–{hi_v.width_m} ม.",
                confidence=0.75, basis=[lo_v.sku_code, hi_v.sku_code],
                caveats=["เป็นราคาประเมิน (ไม่มีในตารางตรง ๆ) ควรให้คนยืนยันก่อนเสนอลูกค้า"],
                details={
                    "anchor_low": {"sku": lo_v.sku_code, "width": lo_v.width_m, "price": lo_p},
                    "anchor_high": {"sku": hi_v.sku_code, "width": hi_v.width_m, "price": hi_p},
                    "price_per_sqm": _per_sqm(est, height_m, width_m),
                },
            )

        # 3) นอกช่วงข้อมูล — ไม่เดา (anti-hallucination)
        widths = [v.width_m for v in same_h]
        nearest = same_h[-1] if not upper else same_h[0]
        return Estimate(
            status="out_of_range", price=None, rail=rail, scope=scope, subcategory=sub_label,
            height_m=height_m, width_m=width_m,
            method="ความกว้างอยู่นอกช่วงข้อมูล — ไม่ประเมินเพื่อกันความคลาดเคลื่อน",
            confidence=0.2, basis=[nearest.sku_code],
            caveats=[f"ความกว้าง {width_m} ม. นอกช่วงที่มี ({min(widths)}–{max(widths)} ม.) "
                     "ต้องให้ทีมประเมินด้วยมือ"],
            details={"available_widths": widths},
        )

    # ---- ต้นทุนค่าติดตั้ง = รวมติดตั้ง - ราคาบาน ----
    def installation_cost(
        self, *, width_m: float, height_m: float, subcategory: str | None = None,
        gate_type: str | None = None, rail: str = "single",
    ) -> Estimate:
        bare = self.estimate(width_m=width_m, height_m=height_m, subcategory=subcategory,
                             gate_type=gate_type, rail=rail, scope="bare")
        inst = self.estimate(width_m=width_m, height_m=height_m, subcategory=subcategory,
                             gate_type=gate_type, rail=rail, scope="installed")
        if bare.price is None or inst.price is None:
            bad = bare if bare.price is None else inst
            bad.method = "คำนวณค่าติดตั้งไม่ได้ — " + bad.method
            return bad
        delta = inst.price - bare.price
        conf = min(bare.confidence, inst.confidence)
        return Estimate(
            status="exact" if bare.status == "exact" and inst.status == "exact" else "interpolated",
            price=delta, rail=rail, scope="installation_only",
            subcategory=bare.subcategory, height_m=height_m, width_m=width_m,
            method="ค่าติดตั้ง = ราคารวมติดตั้ง - ราคาบาน", confidence=conf,
            basis=sorted(set(bare.basis + inst.basis)),
            details={"bare": bare.price, "installed": inst.price},
        )


def _as_float(v: object) -> float | None:
    try:
        return float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _per_sqm(price: int | None, h: float | None, w: float | None) -> float | None:
    if price is None or not h or not w:
        return None
    return round(price / (h * w), 2)
