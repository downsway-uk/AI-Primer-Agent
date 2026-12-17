# Task: Consolidate Software Logs & System Health Information Panes

## 1. Goal / Symptom
Simplify the `System Administration` sub-tabs by combining duplicate/split info & log panes:
1. **`System Administration -> Software`:** Combine `Supplementary Instructions (Hover over any item above)` and `Setup Log & Hover Health Diagnostics` into a single **`Software Logs`** pane that automatically displays hovered item guidance/diagnostics when idle and live setup/install/update logs when actions run.
2. **`System Administration -> System Health & Logs`:** Combine `System Configuration & Health Snapshot` and `Sanitized Usage & Error Log` into a single unified **`System Health & Sanitized Logs`** information panel.

## 2. Findings / Root Cause
- Both sub-tabs previously split vertical space across two separate `LabelFrame` + `ScrolledText` widgets inside a `PanedWindow`, shrinking the visible text area and duplicating log/status chrome.

## 3. Changes Made
- `C:\Development\IDE_Tools\bin\dev_hub.py`:
  - **`Software` tab:** Replaced `note_box` + `log_box` with a single `self.setup_log_box` (`"Software Logs"`) + `self.setup_log` (`self.note_txt = self.setup_log`), backed by `self._setup_log_history` and `self._setup_showing_note` so hovering displays item instructions + recent activity cleanly when idle without interrupting streaming install/update logs while busy.
  - **`System Health & Logs` tab:** Replaced `self.adm_paned` (`health_box` + `log_box`) with a single `self.adm_info_box` (`"System Health & Sanitized Logs (DPAPI Protected — Usernames, Passwords & API Keys Redacted)"`) + `self.adm_log_out` (`self.adm_health_out = self.adm_log_out`), rendering the System Configuration & Health Snapshot and filtered Sanitized Usage & Error Log together in `_admin_refresh_logs()`.
- `C:\Development\IDE_Tools\bin\test_dev_hub.py`:
  - Added single-pane consolidation assertions to `TEST-18` (`adm_health_out is adm_log_out`, snapshot + filtered logs rendered together) and `TEST-24` (`len(app.setup_paned.panes()) == 2`, `setup_log_box == "Software Logs"`, `note_txt is setup_log`).

## 4. Verification Results
- `Thonny\python.exe bin\test_dev_hub.py --tier unit --offline-only`: **4/4 PASS**
- `Thonny\python.exe bin\test_dev_hub.py --tier integration --offline-only`: **26/26 PASS**
- `Thonny\python.exe bin\test_dev_hub.py --tier system --offline-only`: **5/5 PASS** (`TEST-06` skipped offline)
- **Total:** **`35/35 PASS (0 failed)`**
