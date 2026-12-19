---
name: github-repo-ops
description: Manage project source code, clean GitHub Desktop syncs, secret & large-file pre-push audits, issues/PRs, and binary Release uploads safely using portable Git and GitHub CLI (gh).
---

# GitHub Repository Operations & Safe Release Publishing

## Tool Resolution (Portable First)
1. **Git:** Prefer `<APP_ROOT>\Software\Git\cmd\git.exe`, falling back to system `git.exe`.
2. **GitHub CLI (`gh`):** Prefer `<APP_ROOT>\Software\GitHubCLI\bin\gh.exe`, falling back to system `gh.exe`.
3. **GitHub Desktop:** `%LOCALAPPDATA%\GitHubDesktop\GitHubDesktop.exe` (open local repo folder directly for visual review & push).

## Mandatory Pre-Push Safety Checklist (Public & Private Repos)
Before staging, committing, or pushing any repository:
1. **Verify `.gitignore` excludes ALL runtime, secret, and large binary folders:**
   - Never commit `Data\vault.dpapi`, `Data\hub.db`, `*.dpapi`, `*.db`, `*.bak`, `.env`, `secrets.json`, `sessions.db`, `*.pem`, `*.key`, `Logs\`, `History\`, `Backups\`, `Archive\`, `Software\`, `Cline\`, `LocalLLM\`, `node_modules\`, `__pycache__\`, or `Releases\*.exe`.
2. **Run a Secret & Large-File Audit (`bin\hub_github.py` / `scan_for_secrets_and_large_files`):**
   - Block any real API key (`sk-...`, `AIza...`, `ghp_...`, `github_pat_...`), PEM private key, Bearer token, or credential file.
   - Block any file exceeding **50 MB** (GitHub rejects blobs >100 MB in Git history).
3. **Inspect `git status --short` and `git diff --stat`** before committing; never force-push (`git push --force`) without explicit user approval.

## Workspace-to-GitHub-Desktop Sync Workflow
When developing in a live runtime folder (e.g., `C:\Development\AI\AI Agents\AI Primer Agent`) and publishing via a clean GitHub Desktop folder (e.g., `C:\Development\GitHub\AI-Primer-Agent`):
1. Run `.\Scripts\sync_to_github.ps1` (or click **Sync to GitHub Folder** in **Project Explorer -> Project Details**) to mirror strictly clean source code, `Scripts\`, `Skills\`, `Projects\Templates\`, root `AI_Primer_Agent.exe` / `QUICKSTART.txt`, and public docs while preserving `.git\`.
2. Run **Secret Audit** to confirm `0` secrets and `0` oversized files.
3. Review changes in **GitHub Desktop** (or `git diff`) before committing and pushing.

## Publishing Compiled Binaries (`.exe` / Offline Archives)
Never commit large offline installers (`AI_Primer_Agent_Offline_Setup.exe`, ~475 MB) to Git history. Publish them as **GitHub Release assets** (up to 2 GB per asset):
```powershell
& 'Software\GitHubCLI\bin\gh.exe' auth status
& 'Software\GitHubCLI\bin\gh.exe' release create v2.0.0 `
    'AI_Primer_Agent.exe' `
    'QUICKSTART.txt' `
    --title 'AI Primer Agent v2.0.0' `
    --notes 'Single portable AI_Primer_Agent.exe with built-in first-run setup.'
```
