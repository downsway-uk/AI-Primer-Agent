# 2026-11-27 - Apple Mail Silent Send Failure (MacBook)

## 1) Target & Symptom
- **Target:** `Francess-MacBook-Pro.local` (`192.168.1.130`, user `francesjordan`, macOS 26.2 `arm64`, Apple Mail 16.0 build `3864.300.41.1.7`), accessed via temporary zero-key PuTTY/Plink shared session (`C:\Development\IDE_Tools\SysOps\MacOS\connect_macos_v2.ps1`).
- **Symptom:** Apple Mail received GoDaddy cPanel emails (`frances@francesjordan.co.uk`) normally, and iPhone/iPad sent and received normally using identical credentials, but most (not all) send attempts on the MacBook failed silently without reaching recipients.

## 2) Diagnostic Findings & Root Cause
- **Verified Healthy:**
  - `Accounts4.sqlite`: SMTP (`0A718BC0-0397-4E0D-8AB5-3AE8ECBA3615`) configured for `mail.francesjordan.co.uk:465` (`SSLEnabled=true`, `SSLIsDirect=true`, `AuthenticationScheme=PLAIN`); IMAP (`60E04F63-DDE7-4262-AAD2-2FA7D3C27EBA`) configured for `mail.francesjordan.co.uk:143` (`SSLEnabled=true`, `SSLIsDirect=false`, `ServerPath=INBOX`).
  - DNS (`92.205.174.100`), Let's Encrypt TLS certificates on ports `465` and `993` (`Verify return code: 0 (ok)`, SAN includes `mail.francesjordan.co.uk`), network (no VPN/proxy/system extensions), `Envelope Index` (`PRAGMA quick_check = ok`, `Outbox = 0`), and SMTP authentication (`235 Authentication succeeded`, zero SMTP rejections over 48 hours).
- **Root Cause Identified:**
  - `~/Library/Containers/com.apple.mail/Data/Library/Preferences/com.apple.mail.plist` had `"SpellCheckingBehavior" => "SpellCheckingOnSendEnabled"` (**Mail -> Settings -> Composing -> Check spelling: "When I click Send"**) with `"CheckGrammarWithSpelling" => true`.
  - Unified logs (`/usr/bin/log show`) and Mail's SMTP wire log (`mail.francesjordan.co.uk-0A718BC0...txt`) proved that on every failed send (`11:25:02`, `11:49:54`, `11:52:10`, `21:44:08`), Mail passed `ComposeViewController: sendValidationWarnings returned 0 warnings`, transferred focus into `CursorUIViewService` / `viewbridge-key-window` for pre-send spell/grammar checking, **aborted before ever calling `DeliveryQueue` or SMTP**, and autosaved the unsent email into `Drafts` 10–20 seconds later.
  - Only very short/flag-free messages (e.g., `HI`, `test`, `Test` on Nov 26) reached `ComposeBackEnd: Starting delivery of message` and delivered over SMTP.
- **Secondary Observations:**
  - Mail Connection Doctor logging (`LogActivityToFile = true`, `LogActivityOnAllPorts = true`) generated ~486 MB of IMAP log in `~/Library/Containers/com.apple.mail/Data/Library/Logs/Mail/`.
  - IMAP is using port `143` + STARTTLS; port `993` + direct TLS is verified healthy as an optional hardening step.

## 3) Repair & Rollback Plan
- **Primary Fix (Applied by User in Mail GUI):** Changed **Mail -> Settings -> Composing -> Check spelling** from **When I click Send** (`SpellCheckingOnSendEnabled`) to **As I Type** (`InlineSpellCheckingEnabled`).
  - *Rollback:* Change **Check spelling** back to **When I click Send** in Mail Settings -> Composing.
- **Temporary Sleep Prevention Revoked:** Stopped `caffeinate -dims -t 3600` (`kill 1330`) after diagnostics completed.
  - *Rollback (if needed again):* Re-run `connect_macos_v2.ps1` or `nohup caffeinate -dims -t 3600 </dev/null >/dev/null 2>&1 &`.
- **Optional Follow-Up Left to User:**
  - Uncheck **Log Connection Activity** in **Mail -> Window -> Connection Doctor** and clear `~/Library/Containers/com.apple.mail/Data/Library/Logs/Mail/` (~486 MB).
  - Optionally switch IMAP port from `143` to `993` (SSL/TLS).
  - Turn **Allow full disk access for remote users** and **Remote Login** OFF in macOS System Settings when finished.

## 4) Post-Fix Verification
- **Apple Mail Send Test:** User confirmed Apple Mail now sends emails cleanly.
- **Preference Verified:** `SpellCheckingBehavior` confirmed as `InlineSpellCheckingEnabled`.
- **Sleep Prevention Revoked & Verified:**
  - `kill 1330` executed cleanly.
  - `pgrep -fl caffeinate` -> `NO_CAFFEINATE`.
  - `pmset -g assertions | grep -i caffeinate` -> `NO_CAFFEINATE_ASSERTIONS`.
