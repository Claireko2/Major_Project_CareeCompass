$ErrorActionPreference = "Stop"

$PgRestore = "C:\Program Files\PostgreSQL\17\pgAdmin 4\runtime\pg_restore.exe"

$BackupFile = "C:\Users\colle\DOCUME~1\CAREER~1.BAC"

if (-not (Test-Path $BackupFile)) {
    throw "Backup file does not exist."
}

$Contents = & $PgRestore --list $BackupFile

if ($LASTEXITCODE -ne 0) {
    throw "Unable to read backup file."
}

$RequiredTables = @(
    "skills",
    "skill_aliases",
    "skill_concepts",
    "skill_concept_reviews",
    "skill_source_mappings",
    "skill_library_memberships",
    "skill_library_versions",
    "resume_skills",
    "resume_skill_evidence",
    "job_skills",
    "skill_match_details"
)

$Results = foreach ($Table in $RequiredTables) {

    $HasSchema = [bool](
        $Contents -match "\bTABLE public $Table\s"
    )

    $HasData = [bool](
        $Contents -match "\bTABLE DATA public $Table\s"
    )

    [PSCustomObject]@{
        Table = $Table
        Schema = $HasSchema
        Data = $HasData
        Status = if ($HasSchema -and $HasData) {
            "PASS"
        } else {
            "CHECK"
        }
    }
}

$Results | Format-Table -AutoSize

$Results | Export-Csv -Path "$PSScriptRoot\backup_verification.csv" -NoTypeInformation

$Failed = @($Results | Where-Object { $_.Status -ne "PASS" })

if ($Failed.Count -gt 0) {
    throw "Some required tables are missing."
}

Write-Host ""
Write-Host "All required tables passed." -ForegroundColor Green
Write-Host "Verification completed."