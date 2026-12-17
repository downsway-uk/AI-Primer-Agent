AI Primer Agent - Portable Release
==================================

- AI_Primer_Agent.exe (~15.8 MB): Single self-contained portable executable with built-in first-run setup.
  Place AI_Primer_Agent.exe in any writable folder and double-click it:
    1. Automatically downloads required open-source core tools (Python, Node.js, Git, GitHub CLI, Cline)
       into that folder's Software\ subfolder (zero Administrator rights required).
    2. Auto-detects running localhost / LAN LLM servers, or lets you deploy LocalLLM + download a
       model from Hugging Face / direct URL, or connect a Cloud API key (encrypted via Windows DPAPI)
       as LLM 1.
    3. Initializes the execution folder itself as your default Project (with Software\, Data\, LocalLLM\
       auto-ignored) and opens directly into the main Console, where LLM 2 / LLM 3 and additional
       projects can be added anytime.
  (Run build_full_bundle.ps1 -OfflineBundle only if you specifically need a full air-gapped offline archive.)

License & Disclaimer
--------------------
Free and open-source software licensed under the MIT License (see LICENSE).
Provided "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, and with ZERO LIABILITY to the
fullest extent permitted by applicable law. Users bear sole responsibility for reviewing AI-generated
code/commands and maintaining backups before executing any actions.
