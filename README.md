# Elevator Installation-Contract Dispute Complaint Generation System (v2)

**English** | [中文](./README.zh-CN.md)

A web app for legal teams. Lawyers upload case materials: approval forms, installation or sales contracts, and elevator supervision inspection reports. An agent then does several things:

- checks the materials in, extracts fields, and cross-validates them;
- applies the lawyer-confirmed drafting rules to derive the plaintiff, elevator counts, penalties and the competent court.

After the lawyer reviews and confirms, the app generates a civil complaint as a Word document in one click, with the filled-in text highlighted in yellow for a final check. If the contract specifies arbitration, it generates an arbitration application instead.

> **v1 → v2**: v1 was a fixed pipeline (`upload → checklist → extract → validate → generate`) with hard-wired control flow. v2 makes the core **agentic**. A tool-equipped LangGraph agent drives the control flow, OCRs only the scanned pages it needs, self-checks with deterministic code, and pauses at key disagreements to ask the lawyer (human-in-the-loop).
>
> **Current status**: deployed for lawyer trials (UAT), to validate AI extraction accuracy and the lawyer experience. The site has a Chinese login page, invite-only accounts and HTTPS. Case state is stored in a local SQLite database, so review can resume after a restart, and it is purged automatically after 7 days. Separately, **production case snapshots** (the uploaded originals, recorded model responses and the lawyer's final fields) are kept for 180 days, with the law firm's consent, and are used only for evaluation and extraction-quality statistics. Snapshots can also keep the generated complaint text and any final draft (定稿) a lawyer chooses to hand back; this is off by default.
>
> **Recently shipped**:
> - **My cases and background analysis** ([#359](https://github.com/phootako630/legal-doc-gen/issues/359), [#373](https://github.com/phootako630/legal-doc-gen/issues/373)): leave a case and pick it up again within 7 days; analysis keeps running meanwhile.
> - **Native Word export** ([#381](https://github.com/phootako630/legal-doc-gen/issues/381)): a real `.docx` in the lawyers' own layout.
> - **Filing register** ([#392](https://github.com/phootako630/legal-doc-gen/issues/392)): admins see which filing requests have been worked on, and can assign them to lawyers.
> - **Merged-PDF splitting**: a whole case sent as one PDF can be split on the upload page.
> - **User guide**: built into the app, with a separate tab for admins.

## Demo

All data below is synthetic (`backend/eval_fixtures/虚构安装案A`: approval form, a scanned installation contract and three inspection reports).

**1. Upload, confirm material types, read the materials, and a lawyer breakpoint.** The contract keeps back retention money, so the agent pauses and asks whether the debt claimed includes it.

![Upload and processing](docs/media/demo-upload.gif)

**2. Review workspace.** Selecting a field opens its source page in the material panel, with a box around the matched text on text pages; ↑ / ↓ move between fields.

![Review workspace](docs/media/demo-review.gif)

**3. Preview and Word export.** Filled-in text is highlighted in yellow for the final check.

![Preview and export](docs/media/demo-preview.gif)

## At a glance

### Architecture

- **Three layers.** A React single-page app (upload → processing → review → preview) talks to a FastAPI backend. The backend runs a LangGraph agent, and the agent calls framework-agnostic tools in `backend/app/services/`.
- **Agent graph.** One case runs through a fixed set of nodes:
  1. `approval_ocr`: OCR a scanned approval form.
  2. `intake`: check which materials were uploaded. This is plain code.
  3. `case_contract`: when several contracts are uploaded and at least one is scanned, OCR the first pages of each scan and pick the contract whose number matches the approval form. Later steps see only that contract.
  4. `contract_choice`, `orders`: when no single contract can be identified, pause and ask the lawyer: sue on one contract, one master contract plus orders, a merged claim (not supported yet), or not sure. For orders, read their quantities and amounts and list them against the approval form for the lawyer to check. For the last two answers nothing is taken from the scanned contracts; those fields stay blank for the lawyer to check.
  5. `extract`: the LLM extracts fields as structured output.
  6. `ocr_augment`, `report_ocr`, `signature_ocr`, `contract_scan`: OCR scanned contracts and reports page by page, stopping once the needed clauses are found; re-read the signature block when the signing date is covered by a stamp; read the equipment list.
  7. `qty_check`, `retention`, `validate`: lawyer breakpoints.

  Each breakpoint is a LangGraph `interrupt`. The case state is checkpointed to SQLite, so the lawyer can answer, refresh or come back later, and the agent resumes from the same point.
- **Division of labour.** The LLM only reads values and clause text out of the materials. Deterministic Python code does everything else:
  - matching each value back to its source page;
  - reconciling amounts and elevator counts;
  - applying the lawyer-confirmed drafting rules;
  - filling the complaint template.

  The backend lays the filled complaint out as a Word file and returns it together with the web preview. Edits on the review page re-run the same checks immediately (`POST /api/validate`, no model calls).
- **External services.** DeepSeek is the LLM, with Qwen as the fallback. Qwen multimodal via DashScope does the OCR. API keys stay on the server.

Details: [System architecture](#system-architecture) and [Data flow](#data-flow-agent-session--human-in-the-loop).

### Evaluation

- **Real cases.** `backend/scripts/eval_cases.py` runs the full pipeline, without the browser, on real cases whose complaints a lawyer has already written. It scores the result field by field. The latest run covered 14 real cases and got 311 of 312 scored fields right (over 99%), with no silent errors. Real cases stay on the server and are never committed.
- **Synthetic cases in CI.** Every pull request replays 62 fully synthetic cases in [`backend/eval_fixtures/`](./backend/eval_fixtures/README.md), using recorded OCR and LLM responses, so it needs no network and costs nothing. The job fails if any field gets worse against the committed baseline, a field expected to show as normal gets a needless warning, a checked page number becomes wrong, or a change sends a request that was never recorded.
- **Beyond accuracy.** Reports also count:
  - fields taken from the wrong source file;
  - *silent errors*: wrong values that the review page shows as normal.

  Each wrong or missing field is also attributed to a cause, using only the recorded OCR text:
  - extraction error;
  - suspected OCR misread;
  - page never OCR'd;
  - value not from OCR;
  - rule-derived wording.

  The cause shows whether to work on OCR or on extraction next.
- **From production back to eval.** Production keeps a 180-day snapshot of each case. A case the lawyer exported can be turned into an eval case and replayed for free, with the lawyer's final fields as the answer key. The snapshots also feed an extraction-quality report: which fields lawyers change, and silent errors.
- **Judge and tracing.** Rule-built sentences can be scored by an allow-listed LLM judge (warn-only in CI, being calibrated). `--langfuse` sends each case's calls to a self-hosted Langfuse for inspection.

Details: [Evaluation](#evaluation).

---

## Core principles

- **AI never makes the final call.** The agent only extracts, validates and proposes; the lawyer confirms and edits. It pauses to ask at key disagreements:
  - conflicting fields;
  - elevator counts that do not match, or that no acceptance report confirms;
  - the retention-money ratio.

  Missing materials are flagged on the upload page instead: the lawyer can add files or choose to continue with what was uploaded.
- **Validation is code, not LLM.** Deterministic Python handles amount reconciliation, the three-source quantity comparison, format checks, and the calculations in the lawyer rules (penalty amount, start date, court name, etc.). The LLM only pulls out the numbers and the clause text.
- **Traceable provenance.** Every field value is tagged with its source file and a **verified page number** found by per-page anchoring, never one the LLM reports itself.
- **A gap beats a fabrication.** Uncertain fields are marked missing and never invented. A value that does not anchor back to the source is flagged "to verify", both on the review page and in the complaint.
- **Template rendering, not free generation.** The complaint is filled deterministically from structured fields into the lawyers' template. The LLM never writes the full text.

---

## Features

| Feature | Details |
|---|---|
| Material parsing | Text PDFs, Word files and scanned PDFs (≤ 200 MB per upload). When the client sends the whole case merged into one PDF, the lawyer splits it by page thumbnails on the material confirmation step, moving misplaced pages back to the material they belong to; missing materials can be added without re-uploading. A scanned PDF that carries a scanner's hidden text layer is treated as a scan and re-OCR'd. Scans are never OCR'd whole: the agent reads only the pages it needs (payment / breach / dispute clauses, signature page, equipment list, acceptance reports) and stops once it finds them, capped per case at 80 pages of scanned contracts; the first page of every scanned acceptance report is read, plus at most 30 further report pages, and reading continues past that only while fewer elevators have been counted than the contract lists; 200 pages overall. A page that fails or comes back incomplete is retried once; if a clause may be on a page that still could not be read, the field stays blank and says which page, instead of being treated as "not in the contract". A file whose type can only be told from its title (e.g. a scan named with just a number) has only its first page OCR'd at upload. |
| Material confirmation | After upload, each file shows its detected type (approval form / contract / supplementary agreement / acceptance report / strategic or framework contract / variation, quotation and settlement documents, which are not read: the lawyer checks those amounts). The lawyer can correct it from a dropdown, and the missing-materials check is recomputed. |
| Extraction & anchoring | Structured fields are read straight from the approval form, and contract clauses are kept verbatim. Each value is matched back to the source page by page; values with no match are flagged "to verify". Matching depends on the kind of value: amounts and dates also match equivalent spellings (`90,000.00` ↔ `90000`); addresses and elevator counts are never matched as if they were amounts. Literal matches respect digit boundaries, decimals included, so `90000` does not match inside `90000.50` or an account number. The defendant's address and legal representative are taken only from business-registry materials. |
| Cross-validation | Amount reconciliation (total = paid + unpaid), elevator counts across signing / contract / acceptance, credit-code check digit, dates. |
| Lawyer drafting rules | Several rounds of lawyer-confirmed rule sheets, implemented as code in `services/derived_fields.py` and `services/payment_nodes.py`. They cover:<br>• plaintiff naming (HQ + branch, or an independent subsidiary)<br>• sales vs. installation wording<br>• elevator-count basis (including VGE home elevators)<br>• citing the payment milestones the debt falls under (matched by the cumulative ratio of paid + unpaid)<br>• supplementary agreements and strategic / framework contracts (clauses only)<br>• penalty vs. late-payment interest (rate-based, lump-sum, fixed daily amount, caps)<br>• retention money not yet due (claim only the part already due)<br>• paid / unpaid ratios<br>• competent court and jurisdiction sentence (left to the lawyer when the clause only refers to another agreement that has not been read)<br>• switching to an arbitration application |
| Lawyer breakpoints | Pauses on field conflicts, elevator counts that differ between contract and acceptance reports (or have no acceptance count to confirm them), and contracts with retention money (the lawyer picks "paid up to X% of the contract price"). It resumes once the lawyer decides; an answer the lawyer is not sure of can be left blank. |
| Review page | A Chinese field table with status, source and page, grouped into parties / contract & amounts / payment & breach clauses / jurisdiction & document, with a "needs attention only" filter. Every field is editable, and each field has a button for submitting feedback on it. After each edit the "needs attention" list (需处理), conflict marks and readiness are recomputed by code, so they always match the complaint. Scanned files and text PDFs can be viewed in the review workspace (text PDFs are kept for 7 days like scans). Edits are saved to the server automatically, and a refresh goes straight back to the case. When a case is open in two places, the older page cannot overwrite newer content. |
| My cases | Lists the cases the lawyer started that have not been purged yet: defendant, project, start time, status (analysing / waiting for your choice / to review / complaint generated / analysis failed) and days until purge. After switching computers or closing the browser, the lawyer signs in and carries on from the list. Analysis runs in the background: the lawyer can leave the progress page to upload or review other cases, each account can have 2 analyses running at once, and a notice appears at the bottom right when one ends. A failed analysis can be re-run from where it stopped, without uploading again. Only the account that started a case can see it; it expires after 7 days and can no longer be opened (production case snapshots are kept separately for 180 days, see below). |
| Review workspace | The field table on the left, the uploaded materials on the right; selecting a field jumps to its page. PDFs are rendered in the browser with PDF.js (range requests, self-hosted fonts). On text pages the backend computes the boxes from the anchored match and the frontend draws them; scanned pages only jump to the page; Word files show their parsed text with the match highlighted. The panel also explains:<br>• missing fields, listing the pages that were and were not read<br>• "not found in the source" fields<br>• conflicts, with one tab per source (also at breakpoints)<br>• fields the lawyer edited, rule-derived fields and values found in several places<br>Layout adapts to three widths (side by side, side by side with a collapsed sidebar, or a drawer), and the splitter is draggable and remembered. ↑ / ↓ move between fields and Enter edits. This is the only review view; there is no switch back to the old page. |
| Complaint export | The preview shows how many blanks still need filling, and lists each one with the reason it is empty. The download is a native Word file (`.docx`), laid out like the lawyers' own complaints, with the yellow highlights kept for a final check. The preview uses closely matching fonts, indents, blank lines and signature placement. The file arrives together with the preview, so downloading works offline; after the login expires the lawyer may have to sign in again first, and can then download it without regenerating. |
| Plaintiff info table | A firm-wide table of plaintiff credit codes, legal representatives and addresses. Anyone can view or download it as Excel; uploading a new version or restoring an old one needs the admin role. |
| Login & accounts | An admin creates invite links on the account page; the lawyer opens the link, sets a password, and then logs in with their phone number (no public sign-up, no SMS). A forgotten password is handled with a one-time reset link from an admin. Sessions last 7 days, lawyers can change their own password, and repeated wrong passwords lock the login. There are two roles, lawyer and admin: admins invite and disable accounts, update the plaintiff table and maintain the filing register, but cannot open other lawyers' cases. |
| Filing register (起诉登记表) | Admins record each filing request the firm receives (paste the attachment's file name, or import / export Excel). The system matches cases by contract number and shows who is working on it and when the complaint was generated; requests not started after 3 days are highlighted. It shows only the contract number, defendant, project, lawyer and times, never case contents. Admins can assign a request to a lawyer (指派律师), who then sees it, read-only, without the notes or who actually handled it, and confirms receipt (已收到); admins see who has not confirmed yet and the assignment history. When one defendant has several unfinished requests, the table points it out so lawyers can decide whether to file them together. |
| User guide (使用说明) | The last item in the left navigation. Lawyers see the steps of a case, what to do for each field status, and what to check before and after downloading; admins also get a tab on accounts, the plaintiff info table and the filing register. A frontend test checks the button names and time limits it quotes against the UI and the backend config. |
| Operations | The run log records field keys, timings, tokens and account names, never case content. On top of it:<br>• usage per account, and a list of lawyer feedback (field feedback from the review page, and general feedback sent from the header button on any step)<br>• cost per case / node / model (from configured unit prices), fixed error categories, how long lawyers wait at breakpoints and how often they abandon<br>• a daily summary written on the server, with alerts when thresholds are crossed (failed analyses, OCR failure rate, model fallbacks, paid-key use, key connectivity); when a sending mailbox is configured, a daily feedback digest email to the maintainer (the summary, the previous day's general feedback, field feedback without the lawyers' comments, and 7-day field feedback counts)<br>• browser errors and API 5xx reported from the frontend (error type and step only, never the message text)<br>GitHub Actions deploys after approval. Health checks are split into liveness (`/healthz`) and readiness (`/readyz`: database read/write, free disk, keys configured), and a deploy that is not ready rolls back automatically. CI also audits backend and frontend dependencies for known vulnerabilities, and Dependabot proposes updates weekly. |
| Production case snapshots | Each case keeps a snapshot: the uploaded originals, the recorded LLM / OCR responses, each breakpoint's question and the lawyer's answer, the fields and validation results handed to the lawyer, and the fields the lawyer finally confirmed. Kept for 180 days, directories 0700 and files 0600; a failed snapshot write never affects the lawyer's flow. With `FINAL_DRAFT_ENABLED` on, every generation also stores the complaint text the system produced, and lawyers can choose to hand back the final draft (定稿, the Word file they actually used) from the preview or My cases, or mark it as used unchanged; both are deleted with the snapshot. After the case expires, a draft that was never handed in can still be uploaded from My cases (see [ADR 0003](docs/adr/0003-keep-final-drafts.md)). Uses:<br>• export as eval cases and replay them strictly on a developer laptop at no cost, with the lawyer's final version as the expected answer<br>• extraction-quality statistics straight from the snapshots: which fields lawyers change most, silent errors, whether confidence tracks the edit rate, and whether a breakpoint always gets the same answer |

---

## Tech stack

| | |
|---|---|
| Frontend | React 19 + Vite + TypeScript (strict) + Tailwind CSS + shadcn/ui + TanStack Table; PDF.js (`pdfjs-dist`) for the review workspace; Three.js for the login-page scene |
| Backend | FastAPI (Python 3.11 in CI and Docker) + PyMuPDF (PDF) + python-docx (reads Word materials, generates the complaint `.docx`) |
| Agent orchestration | LangGraph (state graph + `interrupt` breakpoints + SQLite checkpoint; graph and checkpoints only, no full LangChain) |
| OCR | Qwen multimodal via Alibaba Cloud DashScope (international), default `qwen3.8-flash`, with an optional paid backup key; `DASHSCOPE_HOST` switches to the mainland China endpoint, which needs its own key |
| LLM | DeepSeek API (`deepseek-flash`, served by V4.1-Flash-1017 since 2026-10-17; via the OpenAI SDK with structured output) |
| Eval tracing | Self-hosted Langfuse on a developer laptop, for development and eval only; production does not use it |
| Deployment | Docker Compose (backend + nginx), Let's Encrypt HTTPS, GitHub Actions auto-deploy after approval |

---

## Material types and source reliability tiers

A typical case has three material types that differ greatly in form and reliability, so the agent treats them differently:

| Material | Form | Reliability | Agent strategy |
|---|---|---|---|
| **Approval form** | Parseable text, key–value form | ⭐⭐⭐ highest | **Primary source**: contract type, contracting branch, defendant name, contract no., counts, amounts and contacts are read directly. The defendant's address and legal representative come from the business registry, not from this form. |
| **Acceptance / inspection reports** | Parseable text + stamp image; often phone-photo scans | ⭐⭐ medium-high | **Cross-check source**: credit code, installation site, approval date (latest batch), elevator count (one per report front page). Scanned reports are OCR'd on demand. |
| **Installation / sales contract** | Often a pure scan (needs OCR) | ⭐ noisy | **Clause source**: payment, breach, retention-money and dispute clauses, plus the signature page and equipment list. Only relevant pages are read, and reading stops once the clause is found. |

---

## System architecture

```mermaid
flowchart TB
    subgraph Browser["Browser · React SPA (login page + single-page stepper)"]
        LG["Login / change password / activate account"]
        S1["Step 1 Upload"] --> S2["Step 2 Read materials"] --> S3["Step 3 Review"] --> S4["Step 4 Preview & download"]
        S4 --> DOCX["Word download<br/>saves the .docx returned by /api/generate, no new request"]
        S3 --> MP["Review workspace material panel (PDF.js)"]
        BR["My cases · plaintiff info table · filing register<br/>accounts · user guide"]
    end

    subgraph Server["Server (Docker Compose)"]
        NG["nginx: static files + HTTPS + /api reverse proxy"]

        subgraph Backend["FastAPI backend (not exposed, login middleware)"]
            RAU["/api/auth/*"]
            RU["POST /api/upload<br/>POST /api/upload/split (split a merged PDF)"]
            RA["POST /api/analyze/start (idempotent, returns once accepted, may pause)"]
            RR["POST /api/resume (resume breakpoint)<br/>GET /api/cases · GET /api/case/{run_id} (my cases)<br/>POST /api/case/{run_id}/reanalyze (re-run a failed analysis)<br/>PUT /api/case/{run_id}/edits (autosave)"]
            RG["POST /api/generate (template render + .docx)"]
            RB["/api/branches/* (plaintiff info table)"]
            RREG["/api/register/* (filing register, admins)<br/>/api/my-entries (requests assigned to me)"]
            RFD["/api/case/{run_id}/final-draft · /api/final-drafts/pending<br/>(final drafts, off by default)"]
            RF["POST /api/feedback (field feedback)<br/>POST /api/general-feedback (general feedback)"]
            RV["POST /api/validate (re-check after edits)"]
            RM["GET /api/case/{run_id}/material/* (workspace)<br/>POST /api/case/{run_id}/material-view · POST /api/client-error"]

            subgraph Agent["LangGraph state graph"]
                N0["approval_ocr: scanned approval form OCR"] --> N1["intake"] --> N1b["case_contract: pick the contract by its number"] --> N1c["contract_choice: which-contract breakpoint<br/>orders: order totals"] --> N2["extract"] --> N3["ocr_augment: on-demand contract OCR"]
                N3 --> N4["report_ocr: scanned reports"] --> N4b["signature_ocr: signature block"] --> N5["contract_scan: equipment list / VGE"]
                N5 --> N6["qty_check: count breakpoint"] --> N7["retention: retention breakpoint"] --> N8["validate (conflict breakpoint)"]
            end

            subgraph Tools["services/ pure-function tools (framework-agnostic)"]
                FP["file_parser / file_store"]
                OCR["ocr_engine"]
                ANC["anchoring / provenance / doc_search"]
                VAL["validators / confidence"]
                DER["derived_fields: lawyer rules"]
                REND["complaint_renderer: template fill<br/>complaint_layout / complaint_docx: paragraphs, Word file"]
                RC["review_checks: re-check after edits"]
                MH["material_highlight / word_material: highlight positions"]
                BT["branch_table / branch_registry"]
                REG["register_store / register_match / register_excel"]
            end

            DB[("data/ volume: checkpoints.sqlite · uploads/ (scans + text PDFs, 7 days) · snapshots/ (180 days)<br/>auth.sqlite · register.sqlite · branch_info.json · run_log.jsonl")]
        end
    end

    subgraph External["External services"]
        DS["DeepSeek API"]
        QW["Alibaba DashScope · Qwen OCR"]
    end

    Browser -->|HTTPS| NG --> Backend
    RA & RR --> Agent
    RU --> FP
    RG --> REND
    RB --> BT
    RREG --> REG
    RV --> RC --> VAL
    MP --> RM --> MH
    N2 & N8 --> ANC & VAL & DER
    N0 & N1b & N3 & N4 & N4b & N5 --> OCR
    Agent -.checkpoint.-> DB
    N2 & N3 & N8 -.-> DS
    OCR -.-> QW
```

---

## Data flow (agent session + human-in-the-loop)

```mermaid
sequenceDiagram
    actor Lawyer
    participant FE as Frontend SPA
    participant BE as FastAPI + LangGraph
    participant CODE as Deterministic code (checks / lawyer rules)
    participant LLM as DeepSeek / Qwen OCR

    Lawyer->>FE: Log in, drop PDF / Word files
    FE->>BE: POST /api/upload
    Note over BE: PyMuPDF / python-docx per-page extraction,<br/>scans only flagged is_scanned, raw file stored for OCR
    BE-->>FE: files[] (text / pages / type / scanned?)

    Lawyer->>FE: Confirm material types, split merged PDFs
    Note over FE: Missing materials are flagged here,<br/>the lawyer adds files or continues anyway

    FE->>BE: POST /api/analyze/start (Idempotency-Key)
    BE-->>FE: run_id (returned once accepted, analysis runs in the background, frontend polls progress)
    BE->>CODE: intake (which materials are present)
    BE->>LLM: extract (structured JSON)
    BE->>LLM: missing clauses / signature page / reports → OCR only needed pages
    BE->>CODE: per-page anchoring → real page numbers, lawyer rules derive fields
    opt Count mismatch / retention money / field conflict
        BE-->>FE: pending = confirm / conflict (interrupt)
        Lawyer->>FE: choose count / payable ratio / value
        FE->>BE: POST /api/resume (decisions, may repeat)
    end
    BE->>CODE: validate amounts / three-source counts / credit code / dates
    BE-->>FE: CaseState (fields + checks + readiness, pending=null)

    Lawyer->>FE: Review, edit, send feedback
    FE->>BE: POST /api/validate (on each edit)
    BE->>CODE: re-run checks (no LLM)
    BE-->>FE: validations (panel and conflict marks match the complaint)
    Lawyer->>FE: Click generate
    FE->>BE: POST /api/generate (final fields)
    BE->>CODE: complaint_renderer template fill (no LLM), complaint_docx lays out the .docx
    BE-->>FE: complaint_text (filled slots marked for highlight) + paragraphs + .docx
    FE-->>Lawyer: Preview + Word download
```

---

## Deterministic validation and layered confidence

- **Validation (code, not LLM)**: `validators.py` runs the checks below. Their results are the only authority for the "conflict" status on the review page.
  - Amount reconciliation, with a one-cent tolerance.
  - Three-source elevator count. If the contract and the acceptance reports differ, the agent pauses and the lawyer picks the count, unless the difference is exactly the contract's VGE home elevators, which need no report. If only the approval form differs, the acceptance count is used and the difference is flagged without pausing.
  - 18-digit credit-code check digit.
  - Date validity.
- **Layered confidence**:
  - Hard signals set the status: normal / missing / conflict / to verify.
  - Soft signals give a `confidence` score from 0 to 100, used only to sort the review page and decide which fields start expanded. It is computed as `channel×40 + anchoring×30 + self-consistency×20 + model self-rating×10`.
- **Complaint readiness**: the share of template blanks that have a value and no conflict. It uses the same count as the preview's "N blanks left", and is not shown in the UI: eval and snapshot statistics use it.

---

## Project structure

```
legal-doc-gen/
├── AGENTS.md                        # Instructions for AI coding assistants
├── CLAUDE.md                        # Imports AGENTS.md for Claude Code
├── CODING_STANDARDS.md              # Coding standards (read before writing or reviewing code)
├── REVIEW.md                        # Severity, skip and evidence rules for /code-review
├── GLOSSARY.md                      # Domain glossary (Chinese legal terms)
├── docs/agents/                     # Lawyer-confirmed complaint rules, plus issue-tracker, triage and domain-docs notes
├── docs/adr/                        # Architecture decision records (Chinese)
├── docs/media/                      # README demo GIFs (synthetic data)
├── .claude/skills/                  # Project skills (run-app, case-review, lawyer-questionnaire, …)
├── README.md / README.zh-CN.md      # This file (English / Chinese)
├── prompts/                         # LLM prompts and the complaint template
│   ├── prompt-a-extract.md          # Field extraction (structured)
│   ├── prompt-a-clauses.md          # Clause extraction from scanned contracts
│   ├── prompt-a-order.md            # Quantities and amounts on orders
│   ├── ocr-signature.md             # Signature-block OCR (parties, signing dates)
│   └── complaint-template.md        # Complaint template (placeholders)
│
├── frontend/                        # React frontend
│   ├── scripts/                     # pnpm icons: regenerate favicon.svg / .ico / apple-touch-icon.png
│   │                                # from src/lib/scales-glyph.ts (the logo's single source) + consistency test
│   └── src/
│       ├── components/{auth,accounts,cases,upload,processing,review,preview,branches,register,guide,layout,ui}/
│       │                            # review/: field table, breakpoints, workspace material panel (MaterialPanel, WordText, …)
│       ├── hooks/                   # useComplaintFlow, useLiveValidations, useFieldKeyboard, useReviewLayout, …
│       └── lib/                     # API clients, review fields and groups, review workspace, PDF / Word material,
│                                    # live validation, error reporting, complaint-docx (Word download)
│
├── backend/                         # Python FastAPI backend
│   ├── app/
│   │   ├── main.py  config.py
│   │   ├── routers/{auth,accounts,files,analyze,resume,cases,final_draft,validate,generate,branches,register,my_entries,
│   │   │            feedback,general_feedback,material,client_errors,extract}.py
│   │   ├── agent/{graph,state,nodes,runner,cases,checkpoint,register_sync}.py  # LangGraph graph + SQLite checkpoint
│   │   └── services/                                         # Framework-agnostic pure-function tools
│   │       ├── file_parser  material_type  file_store  file_names  doc_types  pdf_segments  pdf_split  ocr_engine  title_ocr  llm_client  prompt_loader
│   │       ├── extraction  anchoring  provenance  doc_search  validators  confidence
│   │       ├── text_layer  page_reads  contract_toc  case_contract  contract_choice  order_totals  clause_no  clause_location  clause_source  clause_absence  cn_numerals
│   │       ├── ocr_source  lawyer_source (reads a field's source text: from OCR? confirmed by the lawyer?)
│   │       ├── derived_fields  payment_nodes  dispute_choice  acceptance_report  equipment_list
│   │       ├── complaint_renderer  complaint_layout  complaint_docx (complaint text → paragraphs → .docx)
│   │       ├── review_checks  conflict_options  materials  material_location  material_highlight  word_material
│   │       ├── branch_table  branch_registry  excel_rows  company_lookup (placeholder)
│   │       ├── register_store  register_match  register_people  register_excel  # Filing register
│   │       ├── auth_store  account_links  phone_number  login_guard  rate_limit  run_log  progress_table  llm_progress  upload_progress
│   │       ├── daily_summary  cost_summary  error_category  feedback_records  feedback_digest  mailer
│   │       ├── complaint_readiness (readiness & conflict fields, shared by agent / eval / snapshot stats)  readiness (/readyz)
│   │       └── case_snapshot  final_draft  docx_check  case_mention  call_recorder  call_keys  snapshot_store  # Production case snapshots, final drafts and call recording
│   ├── scripts/{manage_users,list_feedback,usage_report,cost_report,daily_summary}.py  # Accounts / feedback / usage / cost & errors / daily summary
│   ├── scripts/eval_cases.py + case_eval/                    # Case eval: per-field scoring on real cases (kept out of the repo)
│   ├── scripts/judge_calibrate.py                            # LLM-judge calibration against human labels
│   ├── scripts/{prompt_length_report,payment_phrasing_stats,text_layer_diagnose}.py  # Diagnostics
│   ├── scripts/{export_snapshots,snapshot_quality}.py        # Production snapshots → eval cases / extraction-quality signals
│   ├── eval_fixtures/                                        # 62 synthetic cases + recorded responses + baseline (CI)
│   └── tests/                                                # pytest (synthetic data)
│
├── deploy/                          # nginx config, cert.sh, deploy.sh, backup.sh, deployment guide (Chinese)
│   └── langfuse/                    # Self-hosted Langfuse (developer laptop, eval only)
├── docker-compose.yml
└── .github/                         # workflows/{ci,deploy}.yml, dependabot.yml, pip-audit-ignore.txt
```

`POST /api/extract` and `GET /api/extract/progress` in `routers/extract.py` are v1 leftovers the frontend no longer calls; analysis progress comes from `GET /api/case/{run_id}/progress`. `POST /api/analyze`, `GET /api/analyze/progress` and `GET /api/analyze/result` stay for pages opened before the upgrade.

---

## Local development

Needs Python 3.11+, Node.js 22.12+ and pnpm.

```bash
# 1. Start the backend
cd backend
pip install -r requirements.txt
cp .env.example .env       # fill in DEEPSEEK_API_KEY and DASHSCOPE_API_KEY
uvicorn app.main:app --reload --port 8000

# 2. Start the frontend
cd frontend
pnpm install
pnpm dev                   # http://localhost:5173, /api/* proxied to :8000
```

Login is off by default in local development (`AUTH_ENABLED=0`), and everyone is treated as an admin. Case data is stored under `backend/data/`. To view text PDFs in the review workspace locally, set `TEXT_PDF_STAGING_ENABLED=1` in `backend/.env` (off by default outside Docker). Without it the review workspace can still show scans and Word files; Word is not affected by this flag.

Checks and tests:

```bash
cd backend && python -m ruff check . && python -m pytest
cd frontend && pnpm lint && pnpm test && pnpm build
```

## Evaluation

Unit tests check each rule in isolation. To see how the whole system does on real cases, `backend/scripts/eval_cases.py` runs it end to end on cases where a lawyer has already written the complaint, and scores it field by field against that complaint.

- **How it scores**: each field is correct, wrong, missing (it would show as "to be filled" in the complaint), or pending (the lawyer has not yet confirmed the rule; listed but not scored). Fields are compared, not whole sentences, because lawyers word complaints differently.
- **Source and silent errors**: an expected field can also name the file it should come from. The value is matched back to the materials with the same logic the app uses, so the source is judged by where the value is actually found, not by where the model says it came from. A *silent error* is a field the review page shows as normal even though it is wrong, should have been flagged for review, or cannot be found in the materials. These are the dangerous ones, so they are counted separately.
- **Free reruns**: OCR and LLM responses are recorded per case, keyed by the request. After a rule change, `--strict` replays the recordings at no cost and without network access; after a model or prompt change, `--mode live` re-records them. Each run is compared field by field with the previous one.
- **Where the cases live**: real cases contain client information, so they stay on the server under `/srv/eval-cases` and are never committed (see [deploy/README.md](./deploy/README.md)).
- **Latest result** (real-case set, October 2026): 14 cases (installation, sales and one integrated supply-and-install contract; litigation and arbitration). 311 of 312 scored fields correct (over 99%) and no silent errors; another 24 fields wait for the lawyers to confirm a rule and are not scored. The latest round of lawyer answers (questionnaire 6) is now in the rules: claim only the amount already due while the warranty runs ([#138](https://github.com/phootako630/legal-doc-gen/issues/138)); sue the company that owns a project department ([#139](https://github.com/phootako630/legal-doc-gen/issues/139)); state an integrated contract's full price with the equipment and installation split ([#140](https://github.com/phootako630/legal-doc-gen/issues/140)); prefer the original strategic agreement over its supplements ([#141](https://github.com/phootako630/legal-doc-gen/issues/141)); and fix clause numbers by checking the contract text, so they no longer depend on how the model wrote them ([#142](https://github.com/phootako630/legal-doc-gen/issues/142)). Earlier in October the score was 293 with three silent errors. Since then these have been fixed: contract numbers with the project name appended ([#125](https://github.com/phootako630/legal-doc-gen/issues/125)); a late-payment clause read as a penalty because the seller's late-delivery penalty sat in the same clause ([#124](https://github.com/phootako630/legal-doc-gen/issues/124)); a payment milestone cited only to the article, not the sub-clause ([#127](https://github.com/phootako630/legal-doc-gen/issues/127)); and a dispute clause that only refers to an un-uploaded strategic agreement ([#126](https://github.com/phootako630/legal-doc-gen/issues/126)), which now leaves the forum blank and asks for the agreement instead of guessing a court.
  - The one remaining miss is a clause number misread by OCR. By design the system does not silently correct OCR text, and it marks scanned values for the lawyer to verify.
- **Case identity**: each case folder is named by contract number and contract type (e.g. `AH1234567_安装`), never by a sequence number. A local copy once paired one case's answers with another case's materials under a numbered folder name.
- **Synthetic case set in CI**: [`backend/eval_fixtures/`](./backend/eval_fixtures/README.md) holds 62 fully synthetic cases with their recorded responses. Each pins down one business path or one past bug, for example:
  - on-demand OCR: reading by the table of contents, stopping after the first batch, a scanner's wrong hidden text layer, a signing date covered by a stamp;
  - retention-money breakpoint, retention not yet due (including warranty periods written as years and months or split across lines), the lawyer fixing the elevator count;
  - strategic / framework agreements, with or without the original, and dispute clauses that offer litigation and arbitration with ticks, blanks or a later choice;
  - several contracts in one case, picked by contract number; a contract page that OCR failed on or read only partly;
  - penalties vs. late-payment interest: lump sums, weekly or two-weekly periods, caps, rates the model missed;
  - anchoring: digit boundaries, decimals, account numbers, house numbers, the defendant's registry materials;
  - cases with deliberate errors that pin down error attribution.

  Several cases have hand-edited recordings that simulate a model mistake, to prove the system flags it instead of showing it as normal. Every pull request replays them strictly in CI and compares each field with a committed baseline. The job fails, naming the case and field, if any field gets worse, a field expected to show as normal gets a needless warning, an expected reminder is missing, a checked page number becomes wrong, or a change makes the system send a request that was never recorded (for example after a prompt edit); the message gives the command to re-record. It needs no API keys.
- **LLM judge** ([#90](https://github.com/phootako630/legal-doc-gen/issues/90)): rule-built sentences (the jurisdiction sentence, the breach-clause citation and so on) are worded differently by different lawyers, so exact matching misjudges them. Such fields can go to a judge model that only answers whether the system's sentence means the same in law as the lawyer's (consistent / inconsistent / can't tell, with a reason). Only allow-listed fields may use the judge; parties, amounts, dates and clause text are always matched exactly. The judge is a domestic model (Qwen via DashScope), different from the extraction model, and its calls are recorded and replayed too. In CI a changed judge verdict only raises a warning. It is being calibrated against the lawyers' own judgement and does not count towards accuracy until then.
- **Tracing**: `--langfuse` records each case as one trace, with every LLM / OCR / judge call's prompt and response and each field's verdict as a score, so you can tell whether an error came from OCR, extraction or a rule. Traces contain case content and may only go to a self-hosted instance (Langfuse Cloud is refused by default); setup is in [deploy/langfuse/README.md](./deploy/langfuse/README.md).
- **Production cases → eval** ([#157](https://github.com/phootako630/legal-doc-gen/issues/157)): cases where the lawyer exported a complaint can be exported with `scripts/export_snapshots.py` into the same layout as the real-case set (originals, the case's own recorded responses, the lawyer's final fields as the expected answer). A strict replay reproduces what the lawyer saw at no cost; every field the lawyer changed scores as wrong, which is exactly where the system erred. If the lawyer handed back a final draft, the export also carries it with the system text, a sentence-by-sentence diff and hints on which fields may have been changed in Word; the answer key is only ever corrected by hand, and `--drafts-only` adds a late draft to a case that was already exported.
- **Extraction-quality signals** ([#74](https://github.com/phootako630/legal-doc-gen/issues/74)): `scripts/snapshot_quality.py` reads the snapshots directly and reports how often each field was filled in, cleared or changed; silent errors (shown as normal on the review page but changed by the lawyer); edit rates by review-page status, source channel and confidence band; which candidate the lawyer picked at each breakpoint; and readiness at hand-off and at export. Joined by run ID with the run log ([#244](https://github.com/phootako630/legal-doc-gen/issues/244)), it also reports review time (median and P90, from first hand-off to the review page to the first complaint export) and, per field, how often the lawyer looked at the field's material and then changed the field (selecting the field in the review workspace; logs from before the workspace launch count the old source-page pop-up). It also lists fields that neither the system nor the lawyer filled in (empty, or still holding the to-be-completed marker 【待补充】), and covers final drafts: how many cases were generated, handed back and marked "unchanged", and which fields may have been changed in Word in the uploaded drafts. The report holds only field keys and counts, never values; a damaged case is skipped and counted without stopping the rest.

## Deployment (UAT / production)

- **How**: `docker compose up -d --build` starts everything in one go: nginx, HTTPS, login and the case-data volume.
- **Auto-deploy**: after a merge to master passes CI and an admin approves it on GitHub, the server is updated automatically. A failed deploy rolls back.
- **Feature flags**: text-PDF staging (`TEXT_PDF_STAGING_ENABLED`) is on in `docker-compose.yml`, approved by the firm; set it to 0 in the root `.env` to roll back. Collecting final drafts (`FINAL_DRAFT_ENABLED`) is off by default; set it to 1 in the same file to turn it on. The review workspace is live and has no flag; a leftover `REVIEW_WORKSPACE_ENABLED` line in an older server's `backend/.env` no longer does anything and can be deleted.
- **Feedback digest email**: set `SMTP_*` and `FEEDBACK_MAIL_TO` in `backend/.env` to have the daily summary and lawyer feedback mailed to the maintainer; without them only the summary file is written.
- **Full steps**: accounts, certificates, backups, and how to read feedback and usage reports are in [deploy/README.md](./deploy/README.md), which is in Chinese.

> Security conventions: API keys live only in the server's `backend/.env`, never in git. Real case files are never committed; all tests use synthetic data.

---

## Migration progress (v1 pipeline → v2 agentic)

| Step | Content | Status |
|---|---|---|
| 1–2 | Tool layer (validators / confidence / anchoring) + unit tests | ✅ |
| 3 | Cross-validation moved out of the LLM into deterministic code | ✅ |
| 4 | Complaint rendered by template fill (no LLM free generation) | ✅ |
| 5 | Agent orchestration (LangGraph + interrupt, frontend and backend) | ✅ |
| 6a | Traceable provenance (real page numbers via per-page anchoring) | ✅ |
| 6b | On-demand OCR (scanned contracts and reports read page by page, stopping once found) | ✅ |
| 7 | Online company lookup: interface in place, lookup API not yet connected. Lawyers currently enter registry details on the review page. | 🚧 |
| — | Go-live: login, SQLite persistence with expiry, Docker + HTTPS, auto-deploy | ✅ |
| 8 | Review workspace: fields and uploaded materials side by side ([#243](https://github.com/phootako630/legal-doc-gen/issues/243)). Live after production acceptance ([#259](https://github.com/phootako630/legal-doc-gen/issues/259)); flag and old pop-up removed ([#260](https://github.com/phootako630/legal-doc-gen/issues/260)) | ✅ |

---

## Out of scope (future iterations)

Finer-grained permissions than lawyer / admin, batch processing, vector search, full LangChain, etc. See [AGENTS.md](./AGENTS.md).
