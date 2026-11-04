# Empório da Música — Customer Support Agent (prototype)

A text-based support agent (WhatsApp-style) for a fictional musical-instrument store in Campo Grande/MS.
Persona: **Mari**, informal-but-professional, as required by the store manual (§7.1).
Python only. Works with **any OpenAI-compatible LLM API** (OpenAI, Groq, Gemini, Ollama…).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # put your key in .env (OPENAI_API_KEY; optionally OPENAI_BASE_URL / LLM_MODEL)
PYTHONPATH=src python -m emporio.cli --verbose            # interactive chat; --verbose shows tool calls
PYTHONPATH=src python -m emporio.cli --session joao       # separate persisted conversation
PYTHONPATH=src python -m emporio.cli --script examples/scenarios.json --outdir examples   # regenerates the example transcripts
PYTHONPATH=src python -m pytest -q tests                  # tests (no API key needed)
```

Provider examples (`.env`): Groq `OPENAI_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=llama-3.3-70b-versatile`;
Ollama `OPENAI_BASE_URL=http://localhost:11434/v1`, `OPENAI_API_KEY=ollama`, `LLM_MODEL=qwen2.5:7b` (needs a tool-calling-capable model).
`NOW_OVERRIDE=2026-02-20T10:00:00` freezes "today" (the dataset is dated 2025–2026; return windows depend on today's date).

## Architecture

```
user msg ─► Agent (function-calling loop, ≤6 tool rounds) ─► LLM ─┐
               ▲ history persisted as JSON per session            │ tool calls
               └───────────── tool results ◄──────────────────────┘
tools (deterministic Python):
  buscar_produtos · detalhes_produto · consultar_pedido · avaliar_devolucao
  buscar_politicas (TF-IDF over manual sections) · status_loja · calcular_parcelamento · calcular_frete
data: 6 CSVs loaded/normalised in memory · policies: PDF → section chunks → retriever
```

## Technical decisions and why

| Decision | Choice | Reasoning |
|---|---|---|
| Approach | **Hybrid: function calling + lexical RAG over the manual** | The questions split cleanly in two: *data* (price, stock, order status) must be exact → typed tools; *rules* (returns, payment, hours) live in prose → retrieval. A SQL agent would let the LLM write queries over customer data (privacy/injection risk) and make business rules (promo vs. PIX, return windows) non-deterministic. |
| Business rules | In Python, not in the prompt | Effective price (active promo only; PIX 5% never stacks on promo), stock/status handling, installment tiers, return deadlines and identity checks are computed by code and covered by unit tests; the LLM only chooses tools and phrases the answer. |
| Retrieval | Section-level chunks + small TF-IDF (stemmed, accent-insensitive) | The manual is 8 pages / 26 chunks. Embeddings would add a dependency, an API cost and opacity for no gain at this size. Chunks follow the manual's own numbering, so answers can be traced to a section. |
| Model | Configurable, default `gpt-4o-mini` | Any model with reliable tool calling works; the code never depends on a specific provider. |
| Interface | CLI (+ scripted runner) | The brief says the focus is the agent. The scripted runner generates the example transcripts from the *real* agent. |
| Persistence | JSON per session (`conversations/`) | Enough for continuity across restarts; history sent to the model is trimmed to the last 30 messages. |
| Prompt | Persona + 12 explicit rules (mapped to manual §7) | Tone, "never state price/stock/deadline without checking the system", scope limits, LGPD, complaint handling (24 business hours) come directly from the manual. |

### Data handling and findings
- Only promotions with `is_active=1` are honoured (4 of 24); expired ones are never offered (§7.3).
- Product `status` (`discontinued`, `coming_soon`) and `stock_quantity=0` make an item *unavailable*; the agent is told to suggest alternatives.
- The catalog contains only guitars, basses, drums/percussion, keyboards, acoustic guitars and ukuleles — **no wind or orchestral-string products** even though the manual says the store sells them. The agent only says what the catalog shows.
- Orders 3 and 20: `total_brl` differs from Σ(items × current price) (R$ 3,450 vs 3,498; R$ 1,400 vs 1,488). Prices may have changed or a discount applied; the agent reports the recorded total and does not recompute.
- There is no real delivery date. For return windows the agent uses `estimated_delivery` as a proxy and the tool says so explicitly.

### Assumptions (ambiguities in the material)
1. **Identity verification (LGPD, §9):** order data is only disclosed when the customer gives the order number **and** the registered e-mail or phone. The brief does not require this; I added it because customer PII is in the dataset.
2. **Conflicting manual rules** are surfaced instead of silently picked: (a) §4.2 says 30 days for defects, §8.1 says 90-day legal warranty; (b) §3 table says R$100 minimum installment for all credit, §3.1 gives tiers (≥R$50 up to 3x, ≥R$80 4–6x, ≥R$100 7–12x) — the tiers are used; (c) two WhatsApp numbers appear ((67) 3341-4444 and 3321-4500); (d) e-mail is written two ways. The agent is instructed to hand such cases to the team.
3. Only "Campo Grande" is treated as the motoboy delivery area (the manual does not list other metropolitan cities). Other cities → Correios/Jadlog, price by CEP (not computable here).
4. Free shipping is for orders **above** R$ 500.00 (R$ 500.00 exactly pays the fee).
5. Holidays are not checked for store hours (no calendar in the data).
6. The agent cannot open tickets or change orders; complaints are "forwarded" in wording only, with the 24-business-hour return time from §7.3.

## Known limitations / with more time
- No automatic evaluation of the LLM's answers; tests cover tools and the loop, not language quality. Next: an eval set (golden questions) with LLM-as-judge plus regression on tool choice.
- Lexical retrieval can miss paraphrases; would add embeddings + reranking if the manual grew.
- No prompt-injection red-teaming beyond the system-prompt rules and tool-level identity checks; no rate limiting or auth.
- Conversation memory is naive truncation; would summarise older turns.
- Real ticketing/CRM integration, holiday calendar, real CEP freight quote, and a proper web/WhatsApp channel.
- Data is read from CSV at startup; production would use the store's database with stock reservation.

## Use of AI assistants
The implementation was produced with **Claude (Anthropic, via Claude Code)** from the brief and the provided files: it read the PDFs/CSVs, proposed the architecture, wrote the code, tests and this README. The data checks above (orphans, totals, unavailable items) were run by script.
> **[TO BE COMPLETED BY THE CANDIDATE BEFORE SUBMITTING: say what you reviewed, changed, ran and verified yourself. This section must reflect what you actually did.]**

## Example conversations
See `examples/*.md` (generated by `--script examples/scenarios.json` against the real agent; each shows the tool calls used).
