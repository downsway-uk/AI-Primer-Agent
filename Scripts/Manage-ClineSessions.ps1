param(
    [int]$Limit = 200,
    [string]$ArchiveRoot = "$env:USERPROFILE\Documents\Cline_Archives",
    [switch]$IncludeRawBackup,
    [switch]$FastDelete,
    [int]$ThrottleLimit = 4,
    [switch]$DryRun
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Get-ClineSessionList {
    param(
        [int]$MaxResults
    )

    $raw_output = cline history --json --limit $MaxResults 2>&1

    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to retrieve Cline history: $raw_output"
        return @()
    }

    try {
        $parsed_json = $raw_output | ConvertFrom-Json
    }
    catch {
        Write-Error "Could not parse JSON from 'cline history --json'. Raw output: $raw_output"
        return @()
    }

    if ($parsed_json -is [System.Array]) {
        $session_items = $parsed_json
    }
    elseif ($parsed_json.sessions) {
        $session_items = $parsed_json.sessions
    }
    elseif ($parsed_json.items) {
        $session_items = $parsed_json.items
    }
    else {
        $session_items = @($parsed_json)
    }

    $normalized_list = foreach ($item in $session_items) {
        $session_id = if ($item.id) { $item.id } elseif ($item.sessionId) { $item.sessionId } else { $null }

        if (-not $session_id) {
            continue
        }

        $session_title = if ($item.title) {
            $item.title
        }
        elseif ($item.task) {
            $item.task
        }
        elseif ($item.prompt) {
            $item.prompt
        }
        else {
            "(No title)"
        }

        $session_date = if ($item.updatedAt) {
            $item.updatedAt
        }
        elseif ($item.createdAt) {
            $item.createdAt
        }
        elseif ($item.timestamp) {
            $item.timestamp
        }
        else {
            ""
        }

        [PSCustomObject]@{
            SessionId = $session_id
            Date      = $session_date
            Title     = ($session_title -replace '\s+', ' ').Trim()
        }
    }

    return @($normalized_list)
}

function Get-SafeFileName {
    param(
        [string]$Text,
        [int]$MaxLength = 60
    )

    $clean_text = $Text -replace '[\\/:*?"<>|]', '_'
    $clean_text = ($clean_text -replace '\s+', '_').Trim('_')

    if ([string]::IsNullOrWhiteSpace($clean_text)) {
        return "session"
    }

    if ($clean_text.Length -gt $MaxLength) {
        return $clean_text.Substring(0, $MaxLength).TrimEnd('_')
    }

    return $clean_text
}

function Show-SessionManager {
    param(
        [array]$SessionList
    )

    $script:SelectedAction = "Cancel"

    $form               = New-Object System.Windows.Forms.Form
    $form.Text          = "Cline Session Manager (Archive / Delete)"
    $form.Size          = New-Object System.Drawing.Size(940, 560)
    $form.MinimumSize   = New-Object System.Drawing.Size(720, 400)
    $form.StartPosition = "CenterScreen"

    # Filter bar
    $filter_label          = New-Object System.Windows.Forms.Label
    $filter_label.Text     = "Filter:"
    $filter_label.Location = New-Object System.Drawing.Point(12, 15)
    $filter_label.AutoSize = $true

    $filter_box          = New-Object System.Windows.Forms.TextBox
    $filter_box.Location = New-Object System.Drawing.Point(55, 12)
    $filter_box.Size     = New-Object System.Drawing.Size(855, 23)
    $filter_box.Anchor   = "Top, Left, Right"

    # DataGridView
    $grid                        = New-Object System.Windows.Forms.DataGridView
    $grid.Location               = New-Object System.Drawing.Point(12, 45)
    $grid.Size                   = New-Object System.Drawing.Size(898, 420)
    $grid.Anchor                 = "Top, Bottom, Left, Right"
    $grid.AllowUserToAddRows     = $false
    $grid.AllowUserToDeleteRows  = $false
    $grid.AllowUserToResizeRows  = $false
    $grid.RowHeadersVisible      = $false
    $grid.SelectionMode          = "FullRowSelect"
    $grid.MultiSelect            = $false
    $grid.BackgroundColor        = [System.Drawing.SystemColors]::Window

    $col_check            = New-Object System.Windows.Forms.DataGridViewCheckBoxColumn
    $col_check.Name       = "Select"
    $col_check.HeaderText = ""
    $col_check.Width      = 36

    $col_id            = New-Object System.Windows.Forms.DataGridViewTextBoxColumn
    $col_id.Name       = "SessionId"
    $col_id.HeaderText = "Session ID"
    $col_id.Width      = 160
    $col_id.ReadOnly   = $true

    $col_date            = New-Object System.Windows.Forms.DataGridViewTextBoxColumn
    $col_date.Name       = "Date"
    $col_date.HeaderText = "Date"
    $col_date.Width      = 155
    $col_date.ReadOnly   = $true

    $col_title              = New-Object System.Windows.Forms.DataGridViewTextBoxColumn
    $col_title.Name         = "Title"
    $col_title.HeaderText   = "Title"
    $col_title.ReadOnly     = $true
    $col_title.AutoSizeMode = "Fill"

    [void]$grid.Columns.Add($col_check)
    [void]$grid.Columns.Add($col_id)
    [void]$grid.Columns.Add($col_date)
    [void]$grid.Columns.Add($col_title)

    foreach ($session in $SessionList) {
        $row_index = $grid.Rows.Add($false, $session.SessionId, $session.Date, $session.Title)
        $grid.Rows[$row_index].Tag = $session
    }

    $grid.Add_CurrentCellDirtyStateChanged({
        if ($grid.IsCurrentCellDirty) {
            $grid.CommitEdit([System.Windows.Forms.DataGridViewDataErrorContexts]::Commit)
        }
    })

    $filter_box.Add_TextChanged({
        $search_text      = $filter_box.Text.Trim().ToLower()
        $grid.CurrentCell = $null

        foreach ($row in $grid.Rows) {
            if ([string]::IsNullOrEmpty($search_text)) {
                $row.Visible = $true
                continue
            }

            $id_val    = "$($row.Cells['SessionId'].Value)".ToLower()
            $date_val  = "$($row.Cells['Date'].Value)".ToLower()
            $title_val = "$($row.Cells['Title'].Value)".ToLower()

            $row.Visible = ($id_val.Contains($search_text) -or $date_val.Contains($search_text) -or $title_val.Contains($search_text))
        }
    })

    # Left-side selection buttons
    $btn_select_all          = New-Object System.Windows.Forms.Button
    $btn_select_all.Text     = "Select All"
    $btn_select_all.Location = New-Object System.Drawing.Point(12, 478)
    $btn_select_all.Size     = New-Object System.Drawing.Size(90, 30)
    $btn_select_all.Anchor   = "Bottom, Left"

    $btn_select_all.Add_Click({
        foreach ($row in $grid.Rows) {
            if ($row.Visible) {
                $row.Cells["Select"].Value = $true
            }
        }
    })

    $btn_deselect_all          = New-Object System.Windows.Forms.Button
    $btn_deselect_all.Text     = "Deselect All"
    $btn_deselect_all.Location = New-Object System.Drawing.Point(110, 478)
    $btn_deselect_all.Size     = New-Object System.Drawing.Size(100, 30)
    $btn_deselect_all.Anchor   = "Bottom, Left"

    $btn_deselect_all.Add_Click({
        foreach ($row in $grid.Rows) {
            if ($row.Visible) {
                $row.Cells["Select"].Value = $false
            }
        }
    })

    # Right-side action buttons
    $btn_archive          = New-Object System.Windows.Forms.Button
    $btn_archive.Text     = "Archive Only"
    $btn_archive.Location = New-Object System.Drawing.Point(480, 478)
    $btn_archive.Size     = New-Object System.Drawing.Size(105, 30)
    $btn_archive.Anchor   = "Bottom, Right"

    $btn_archive.Add_Click({
        $script:SelectedAction = "ArchiveOnly"
        $form.DialogResult     = [System.Windows.Forms.DialogResult]::OK
        $form.Close()
    })

    $btn_archive_del          = New-Object System.Windows.Forms.Button
    $btn_archive_del.Text     = "Archive && Delete"
    $btn_archive_del.Location = New-Object System.Drawing.Point(592, 478)
    $btn_archive_del.Size     = New-Object System.Drawing.Size(120, 30)
    $btn_archive_del.Anchor   = "Bottom, Right"

    $btn_archive_del.Add_Click({
        $script:SelectedAction = "ArchiveAndDelete"
        $form.DialogResult     = [System.Windows.Forms.DialogResult]::OK
        $form.Close()
    })

    $btn_delete          = New-Object System.Windows.Forms.Button
    $btn_delete.Text     = "Delete Only"
    $btn_delete.Location = New-Object System.Drawing.Point(719, 478)
    $btn_delete.Size     = New-Object System.Drawing.Size(95, 30)
    $btn_delete.Anchor   = "Bottom, Right"

    $btn_delete.Add_Click({
        $script:SelectedAction = "DeleteOnly"
        $form.DialogResult     = [System.Windows.Forms.DialogResult]::OK
        $form.Close()
    })

    $btn_cancel              = New-Object System.Windows.Forms.Button
    $btn_cancel.Text         = "Cancel"
    $btn_cancel.Location     = New-Object System.Drawing.Point(821, 478)
    $btn_cancel.Size         = New-Object System.Drawing.Size(89, 30)
    $btn_cancel.Anchor       = "Bottom, Right"
    $btn_cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel

    $form.CancelButton = $btn_cancel
    $form.Controls.AddRange(@($filter_label, $filter_box, $grid, $btn_select_all, $btn_deselect_all, $btn_archive, $btn_archive_del, $btn_delete, $btn_cancel))

    $dialog_result = $form.ShowDialog()

    if ($dialog_result -ne [System.Windows.Forms.DialogResult]::OK) {
        return [PSCustomObject]@{ Action = "Cancel"; Items = @() }
    }

    $checked_sessions = foreach ($row in $grid.Rows) {
        if ([bool]$row.Cells["Select"].Value -eq $true) {
            $row.Tag
        }
    }

    return [PSCustomObject]@{
        Action = $script:SelectedAction
        Items  = @($checked_sessions)
    }
}

Write-Host "Fetching up to $Limit Cline sessions..." -ForegroundColor Cyan
$Sessions = Get-ClineSessionList -MaxResults $Limit

if ($Sessions.Count -eq 0) {
    Write-Host "No Cline sessions found." -ForegroundColor Yellow
    exit 0
}

$Selection = Show-SessionManager -SessionList $Sessions

if ($Selection.Action -eq "Cancel" -or $Selection.Items.Count -eq 0) {
    Write-Host "No action taken. Exiting." -ForegroundColor Yellow
    exit 0
}

$Action           = $Selection.Action
$SelectedSessions = $Selection.Items
$BatchFolder      = Join-Path $ArchiveRoot (Get-Date -Format "yyyy-MM-dd_HHmmss")
$RawSessionsDir   = Join-Path $env:USERPROFILE ".cline\data\sessions"

Write-Host "`nAction: $Action | Selected: $($SelectedSessions.Count) session(s)" -ForegroundColor Yellow

if ($Action -like "Archive*") {
    Write-Host "Archive destination: $BatchFolder" -ForegroundColor Cyan
}

foreach ($selected in $SelectedSessions) {
    Write-Host "  - [$($selected.SessionId)] $($selected.Title)"
}

if ($DryRun) {
    Write-Host "`n[DryRun] No files were archived or deleted." -ForegroundColor Cyan
    exit 0
}

if ($Action -like "*Delete*") {
    $Confirm = Read-Host "`nType 'YES' to proceed with $Action for $($SelectedSessions.Count) session(s)"

    if ($Confirm -ne "YES") {
        Write-Host "Cancelled." -ForegroundColor Yellow
        exit 0
    }
}

if ($Action -like "Archive*" -and -not (Test-Path $BatchFolder)) {
    New-Item -Path $BatchFolder -ItemType Directory -Force | Out-Null
}

$ArchivedCount = 0
$DeletedCount  = 0
$FailedCount   = 0
$ReadyToDelete = [System.Collections.Generic.List[object]]::new()

# --- STEP 1: ARCHIVE (Parallel in PS7, Sequential in PS5.1) ---
if ($Action -like "Archive*") {
    if ($PSVersionTable.PSVersion.Major -ge 7) {
        Write-Host "Archiving $($SelectedSessions.Count) session(s) in parallel (ThrottleLimit: $ThrottleLimit)..." -ForegroundColor Cyan

        $archive_results = $SelectedSessions | ForEach-Object -ThrottleLimit $ThrottleLimit -Parallel {
            $target       = $_
            $batch_folder = $using:BatchFolder
            $raw_dir      = $using:RawSessionsDir
            $include_raw  = $using:IncludeRawBackup

            $clean_text = ($target.Title -replace '[\\/:*?"<>|]', '_' -replace '\s+', '_').Trim('_')

            if ([string]::IsNullOrWhiteSpace($clean_text)) {
                $clean_text = "session"
            }
            elseif ($clean_text.Length -gt 60) {
                $clean_text = $clean_text.Substring(0, 60).TrimEnd('_')
            }

            $html_file     = Join-Path $batch_folder "$($target.SessionId)_$clean_text.html"
            $export_output = cline history export $target.SessionId -o $html_file 2>&1
            $ok            = ($LASTEXITCODE -eq 0 -and (Test-Path $html_file) -and (Get-Item $html_file).Length -gt 0)

            if ($ok -and $include_raw) {
                $raw_source = Join-Path $raw_dir $target.SessionId

                if (Test-Path $raw_source) {
                    $raw_zip = Join-Path $batch_folder "$($target.SessionId)_raw.zip"
                    Compress-Archive -Path $raw_source -DestinationPath $raw_zip -Force
                }
            }

            [PSCustomObject]@{
                Session = $target
                Success = $ok
                Error   = if ($ok) { "" } else { "$export_output" }
            }
        }

        foreach ($res in $archive_results) {
            if ($res.Success) {
                Write-Host "  [OK] Archived $($res.Session.SessionId)" -ForegroundColor Green
                $ArchivedCount++
                $ReadyToDelete.Add($res.Session)
            }
            else {
                Write-Host "  [FAIL] $($res.Session.SessionId): $($res.Error) - Skipping delete" -ForegroundColor Red
                $FailedCount++
            }
        }
    }
    else {
        foreach ($target in $SelectedSessions) {
            $safe_title    = Get-SafeFileName -Text $target.Title
            $html_file     = Join-Path $BatchFolder "$($target.SessionId)_$safe_title.html"
            $export_output = cline history export $target.SessionId -o $html_file 2>&1

            if ($LASTEXITCODE -eq 0 -and (Test-Path $html_file) -and (Get-Item $html_file).Length -gt 0) {
                Write-Host "  [OK] Archived $($target.SessionId)" -ForegroundColor Green
                $ArchivedCount++
                $ReadyToDelete.Add($target)

                if ($IncludeRawBackup) {
                    $raw_source = Join-Path $RawSessionsDir $target.SessionId

                    if (Test-Path $raw_source) {
                        $raw_zip = Join-Path $BatchFolder "$($target.SessionId)_raw.zip"
                        Compress-Archive -Path $raw_source -DestinationPath $raw_zip -Force
                    }
                }
            }
            else {
                Write-Host "  [FAIL] $($target.SessionId): $export_output - Skipping delete" -ForegroundColor Red
                $FailedCount++
            }
        }
    }
}
else {
    foreach ($target in $SelectedSessions) {
        $ReadyToDelete.Add($target)
    }
}

# --- STEP 2: DELETE ---
if ($Action -like "*Delete*" -and $ReadyToDelete.Count -gt 0) {
    $DbPath = Join-Path $env:USERPROFILE ".cline\data\db\sessions.db"

    if ($FastDelete -and (Get-Command python -ErrorAction SilentlyContinue) -and (Test-Path $DbPath)) {
        Write-Host "`nRunning FastDelete on $($ReadyToDelete.Count) session(s)..." -ForegroundColor Cyan

        foreach ($target in $ReadyToDelete) {
            $session_folder = Join-Path $RawSessionsDir $target.SessionId

            if (Test-Path $session_folder) {
                Remove-Item -Path $session_folder -Recurse -Force -ErrorAction SilentlyContinue
            }
        }

        $ids_json = ($ReadyToDelete | ForEach-Object { $_.SessionId }) | ConvertTo-Json -Compress

        if ($ReadyToDelete.Count -eq 1) {
            $ids_json = "[$ids_json]"
        }

        $py_script = @"
import json, sqlite3, sys

db_path = sys.argv[1]
ids = json.loads(sys.argv[2])
placeholders = ','.join('?' for _ in ids)

conn = sqlite3.connect(db_path, timeout=10)
cur = conn.cursor()
cur.execute('PRAGMA foreign_keys = ON;')

tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
total_deleted = 0

for table in tables:
    cols = [r[1] for r in cur.execute(f'PRAGMA table_info("{table}")').fetchall()]

    for col in ('id', 'session_id', 'sessionId'):
        if col in cols:
            cur.execute(f'DELETE FROM "{table}" WHERE "{col}" IN ({placeholders})', ids)
            total_deleted += cur.rowcount
            break

conn.commit()
conn.close()
print(total_deleted)
"@

        $py_output = python -c $py_script $DbPath $ids_json 2>&1

        if ($LASTEXITCODE -eq 0) {
            $DeletedCount = $ReadyToDelete.Count
            Write-Host "FastDelete complete (DB rows removed: $py_output)." -ForegroundColor Green
        }
        else {
            Write-Host "FastDelete failed (is Cline TUI still open?): $py_output" -ForegroundColor Red
            $FailedCount += $ReadyToDelete.Count
        }
    }
    else {
        foreach ($target in $ReadyToDelete) {
            Write-Host "Deleting $($target.SessionId)..." -NoNewline
            $delete_output = cline history delete --session-id $target.SessionId 2>&1

            if ($LASTEXITCODE -eq 0) {
                Write-Host " OK" -ForegroundColor Green
                $DeletedCount++
            }
            else {
                Write-Host " FAILED ($delete_output)" -ForegroundColor Red
                $FailedCount++
            }
        }
    }
}

Write-Host "`nDone. Archived: $ArchivedCount | Deleted: $DeletedCount | Failed: $FailedCount" -ForegroundColor Cyan

if ($Action -like "Archive*" -and $ArchivedCount -gt 0) {
    Write-Host "Archive folder: $BatchFolder" -ForegroundColor Cyan
}