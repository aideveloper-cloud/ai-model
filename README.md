# KGF AI Custom — Data Analysis Engine (W7 / CFO Insights)

AI Custom สำหรับกลุ่มบริษัท **KGF** — เฟส 1, Sprint 1
สาย **Local LLM** + **RAG** บนคลัง 100 SKU แรก (Pareto) แบบ **Read-Only / Human-in-the-Loop**

> หลักการ: **Data Governance & Secure Execution** — AI ไม่แตะ W1–W4 และไม่เขียนกลับ
> ERPNext/FlowAccount โดยตรง ทุกผลลัพธ์ต้องมี `kgf_business_unit` + `kgf_ai_confidence`

---

## สถาปัตยกรรม (Sprint 1 slice)

```
ไฟล์ SKU จริง (CSV/JSON)
   │  ingest (src/ingest)
   ▼
Postgres + pgvector  ◄── embeddings (Ollama: bge-m3 / nomic-embed-text)
   │  retrieve (src/rag)
   ▼
Local LLM (Ollama)  ──►  Structured JSON (schemas/analysis_output.schema.json)
   │                         • kgf_business_unit
   │                         • kgf_ai_confidence  (กัน hallucination)
   ▼
ตารางกลางชั่วคราว / รอ Approve  (Human-in-the-Loop)
```

ทุกอย่างรัน **บนเครื่อง/ในวง LAN ขององค์กร** — ข้อมูลไม่ออกนอก KGF

---

## ติดตั้ง (Quick start)

### 1. Local LLM (Ollama)
```powershell
# ติดตั้ง Ollama จาก https://ollama.com แล้ว:
ollama pull qwen2.5:14b-instruct      # โมเดลวิเคราะห์ (ปรับตาม GPU)
ollama pull bge-m3                     # embedding (รองรับไทย-อังกฤษดี)
```

### 2. Vector DB (Postgres + pgvector)
```powershell
docker compose up -d        # รัน Postgres+pgvector ที่ localhost:5432
```

### 3. Python env
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # แล้วแก้ค่าใน .env
```

### 4. โหลดข้อมูลเข้า Vector DB
```powershell
# (ก) ตรวจการ parse ก่อน โดยยังไม่ต้องเปิด Ollama/Postgres
python -m src.ingest.ingest_skus --file Gate_Price_List.xlsx --source gate `
    --dry-run --dump-csv data/raw/gates_normalized.csv

# (ข) โหลดจริง — price list ประตู/รั้ว (100 รายการ, BU5)
python -m src.ingest.ingest_skus --file Gate_Price_List.xlsx --source gate

# หรือไฟล์ SKU แบบ flat ทั่วไป (ดู data/sample/skus_sample.csv เป็นแม่แบบ)
python -m src.ingest.ingest_skus --file data/raw/skus.csv
```

### 5. ลองวิเคราะห์ (Quick Win)
```powershell
python main.py --bu BU5 "ประตูบานเลื่อนเหล็ก สูง 2 เมตร กว้าง 4 เมตร ราคารวมติดตั้งรางคู่เท่าไร และเทียบกับรุ่น Modern ต่างกันแค่ไหน"
```

### 6. คิดราคา (W6 Pricing Estimator)
```powershell
# ถามภาษาธรรมชาติ (LLM ถอดคำถาม -> Price Engine คำนวณ)
python price.py "บานเลื่อนเหล็ก สูง 2 เมตร กว้าง 4 รางคู่ รวมติดตั้ง 2 บาน"

# เรียกตรงด้วย params (ไม่ต้องใช้ LLM — เหมาะให้ระบบอื่นเรียก)
python price.py --params '{\"items\":[{\"subcategory\":\"บานเลื่อนเหล็ก\",\"height_m\":2,\"width_m\":4,\"rail\":\"double\",\"scope\":\"installed\",\"quantity\":2}]}'
```

---

## W6 Pricing Estimator — "เก่งเรื่องราคา" ทำงานยังไง

> **หลักการกัน hallucination:** LLM **ไม่คำนวณราคาเอง** — ตัวเลขทุกตัวมาจาก
> **Deterministic Price Engine** (`src/pricing/price_book.py`) เท่านั้น

```
คำถาม → [LLM ถอดเป็น params] → [Price Engine คำนวณตรง] → output + kgf_pricing_run_id
```

ความสามารถ:
- **Exact lookup** — ราคาตรงตาม ประเภท × ขนาด × ราง × รวม/ไม่รวมติดตั้ง
- **Interpolation** — ขนาดที่ไม่มีในตาราง ประเมินเชิงเส้นตามความกว้าง (flag ให้คนตรวจ)
- **ปฏิเสธการเดา** — ขนาดนอกช่วงข้อมูล → `out_of_range` ไม่เดาตัวเลข
- **คิดราคาทั้งโปรเจกต์** — หลายรายการ รวมยอด พร้อมระบุ `basis` (SKU ที่ใช้อ้างอิง)
- ทุกผลลัพธ์มี `kgf_pricing_run_id`, `kgf_ai_confidence`, `needs_human_review`

ทดสอบ:
```powershell
python -m tests.test_price_book    # engine คำนวณราคา (8 เทสต์, ออฟไลน์)
python -m tests.test_estimator     # คิดราคาโปรเจกต์ + ตรวจ schema (5 เทสต์, ออฟไลน์)
python -m tests.eval_extraction    # ความแม่น LLM ถอดคำถามไทย (ต้องเปิด Ollama)
```
> eval ล่าสุด: qwen2.5:3b-instruct = **100% field accuracy (15/15 perfect)** บนคำถามจริงที่หลากหลาย
> → **สรุป: 3B พอสำหรับ W5 production** (ไม่ต้องขยับ 7B)

---

## W5 เป็น Service ให้ n8n เรียก (HTTP)

> **หลักการ:** n8n = orchestrator (ผู้สั่งงาน) เท่านั้น · สมองราคาอยู่ในบริการนี้ (in-house owns the AI agent)
> n8n ยิง HTTP เข้ามา → ได้ JSON ที่ validate ผ่าน schema + guardrails ครบ

```powershell
# รัน service
python -m uvicorn src.service.app:app --host 0.0.0.0 --port 8000
# API docs: http://localhost:8000/docs
```

| Endpoint | ใช้ทำอะไร |
|----------|-----------|
| `GET /health` | เช็คสถานะ + จำนวน SKU + auth on/off |
| `GET /w5/subcategories` | รายการหมวดที่รองรับ (ให้ n8n/FE รู้) |
| `POST /w5/price` | ดูราคา — ส่ง `{"query":"..."}` (LLM ถอด) หรือ `{"items":[...]}` (params ตรง) — **ไม่ลง staging** |
| `POST /w5/quotation` | คิดราคา **+ ลงตารางพัก (pending)** รอคนอนุมัติ — ขั้นแรกของ HITL |
| `GET /w5/staging?status=pending` | ดึงรายการรออนุมัติ (Front-end/n8n) |
| `POST /w5/staging/{id}/approve` | คนอนุมัติ — body `{"decided_by":"..."}` |
| `POST /w5/staging/{id}/reject` | คนปฏิเสธ — body `{"decided_by":"...","reason":"..."}` |

> ตั้ง env `W5_API_TOKEN=...` เพื่อบังคับ header `X-API-Key` (ไม่ตั้ง = dev mode เปิด)
> Human-in-the-Loop flow: `/w5/quotation → staging(pending) → approve → (เขียน ERPNext Quotation — รอ key)`
> สถานะเปลี่ยนได้ครั้งเดียวจาก pending (อนุมัติ/ปฏิเสธซ้ำ = 409)

ตัวอย่างที่ n8n จะเรียก (HTTP Request node):
```
POST http://<host>:8000/w5/price
Body: {"query": "บานเลื่อนเหล็ก สูง 2 กว้าง 4 รางคู่ ติดตั้ง 2 บาน"}
```
ผลลัพธ์ทุกครั้งมี `kgf_pricing_run_id`, `kgf_agent_source`, `kgf_business_unit`,
`kgf_ai_confidence`, `needs_human_review` (W5 DoD) + เขียน execution log ที่ `data/logs/w5_executions.jsonl`

**ลำดับใน n8n (ตาม Roadmap):** เรียก `/w5/price` → ถ้า `needs_human_review=true` ส่งเข้า
**ตารางพัก (staging) รอคนอนุมัติ** → อนุมัติแล้วค่อยให้ deterministic workflow เขียน Quotation
(AI ห้าม write ตรงเข้า ERPNext/FlowAccount — กฎข้อ 4)

---

## โครงสร้างโปรเจกต์

| Path | หน้าที่ |
|------|---------|
| `config/settings.py`              | โหลด config จาก `.env` (รวมศูนย์) |
| `schemas/analysis_output.schema.json` | สัญญา output ของ AI (guardrails) |
| `prompts/analyst_system_prompt.md`| System Prompt + กฎ anti-hallucination |
| `src/llm/ollama_client.py`        | client คุย Local LLM + embeddings |
| `src/db/vector_store.py`          | จัดการ pgvector (schema, upsert, search) |
| `src/ingest/`                     | อ่านไฟล์ SKU → embed → เก็บลง DB |
| `src/rag/retriever.py`            | ดึงบริบท SKU ที่เกี่ยวข้อง |
| `src/analysis/analyst.py`         | engine วิเคราะห์ + บังคับ schema |
| `data/sample/`                    | แม่แบบข้อมูล + Data Dictionary |

---

## ขอบเขต Sprint 1 (สิ่งที่ทำในรอบนี้)
- [x] Scaffold + Local LLM serving (Ollama)
- [x] Ingestion 100 SKU → pgvector
- [x] RAG retriever
- [x] Analysis engine + guardrails schema
- [ ] เชื่อม Read-Only API (ERPNext) — Sprint ถัดไป
- [ ] n8n staging table + Human-in-the-Loop approve — Sprint ถัดไป

## สิ่งที่ AI **ห้าม** ทำ (Guardrails ระดับระบบ)
1. ห้ามเขียน/แก้ข้อมูลใน ERPNext หรือ FlowAccount โดยตรง
2. ห้ามแตะตัวเชื่อมข้อมูลหลัก W1–W4
3. ทุก output ต้องมี `kgf_business_unit` และ `kgf_ai_confidence`
4. ถ้าไม่มั่นใจ/ข้อมูลไม่พอ → ต้องตอบ `insufficient_context` ไม่เดาตัวเลข
