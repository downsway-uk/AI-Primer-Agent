# Task: Live Hugging Face GGUF Search

- **Platform:** Python
- **Status:** Completed
- **Updated:** 2026-12-02

## 1. Goal / Symptom
The Portable LLM `Models` list relied solely on a static, hardcoded `MODEL_CATALOG` of older Qwen2.5-Coder / early Qwen3 GGUF models. Users needed live Hugging Face GGUF search so current models (e.g., `Qwen3.5`, `Qwen3-Coder`, `Devstral`, `gpt-oss`, `Gemma 4`) can be discovered, hardware-fit-evaluated against the selected GPU, and pulled directly.

## 2. Findings / Root Cause
- `bin\hub_portable_llm.py` previously read only `MODEL_CATALOG` plus already-downloaded `.gguf` files in `<Target>\PortableLLM\models\`.
- Hugging Face's public `/api/models?search=...&filter=gguf` and `/api/models/<repo>/tree/main` endpoints return exact single-file `.gguf` paths and byte sizes cleanly over our AV-safe `System32\curl.exe --ssl-no-revoke` transport (`< 0.5s` per search).

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\hub_portable_llm.py`:
  - Added `search_huggingface_gguf_repos()`, `list_huggingface_repo_ggufs()`, `search_huggingface_gguf_models()`, `_is_non_standalone_gguf()`, `_extract_quant_tag()`, and `_quant_rank()` using concurrent repo tree inspection, excluding `mmproj` projectors, standalone `mtp-*` / `MTP/*` / `*-draft` / `*-lora` / `*-adapter` / `*-imatrix` sidecars, gated repos, and multi-part split shards (`-00001-of-`) while retaining full standalone models that embed MTP tensors, and annotating every single-file `.gguf` with exact GB size and `evaluate_model_fit()`.
  - Supports both keyword search (e.g., `Qwen3.5`, `Devstral`, `gpt-oss`) and direct `owner/repo` lookup (e.g., `unsloth/Devstral-Small-2-24B-Instruct-2512-GGUF`) to inspect all quantizations.
- `C:\Development\IDE_Tools\bin\hub_portable_llm_ui.py`:
  - Added the **Hugging Face GGUF** live search bar inside `PortableModelManagerPanel` (`hf_entry` with `Enter` binding, `Most Downloaded` / `Trending` / `Most Recent` sort dropdown, `Search HF`, `All Quants`, and `Curated` buttons).
  - Added clickable **Model Name** hyperlinks in column `#1` (`Model (Click Name for Hugging Face Page)`) backed by `get_model_hf_url()` with text-width hit-testing (`hand2` cursor & live URL preview on hover, opens `https://huggingface.co/<repo>` in default browser on click, while clicking whitespace or other columns selects normally).
  - Switching the selected GPU or toggling the `1.2x memory headroom` filter recalculates hardware fit live on active Hugging Face search results without extra network requests.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py` (`TEST-23`), `Project.md`, `Specifications.md`, `Testing.md`:
  - Added automated Hugging Face search, `mmproj`/shard filtering, hardware fit, and UI integration tests in `TEST-23` and updated living docs.
- Rebuilt `C:\Development\IDE_Tools\Releases\AI_DevOps_Agent.exe` so the standalone EXE includes Live Hugging Face GGUF Search.

## 4. Verification Results
- Live Hugging Face check on workstation (`AMD Radeon RX 9060 XT 15.9 GB`):
  - `Qwen3.5` keyword search: 10 hardware-fit rows in `0.43s` (`unsloth/Qwen3.5-9B-GGUF [Q4_K_M]` 5.29 GB `GPU Fast`, etc.).
  - `unsloth/Devstral-Small-2-24B-Instruct-2512-GGUF` direct repo query: 26 single-file quants in `0.18s` (`IQ4_XS` 11.90 GB `GPU Fast`, `Q4_K_M` 13.35 GB `Hybrid GPU+RAM`).
- `bin\test_dev_hub.py`: `--tier unit` **4/4 PASS**, `--tier integration` **24/24 PASS**, `--tier system --offline-only` **5/5 PASS**.
- Rebuilt `Releases\AI_DevOps_Agent.exe` + clean-folder `--smoke-test` **PASS**.
