# Exports docs/rapport/Market-Hardware-Rapport.docx to PDF with Microsoft Word (same layout as the .docx).
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$docx = Join-Path $root 'docs\rapport\Market-Hardware-Rapport.docx'
$pdf = Join-Path $root 'docs\rapport\Market-Hardware-Rapport.pdf'
$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {
    $document = $word.Documents.Open($docx, $false, $true)
    $document.ExportAsFixedFormat([string]$pdf, 17)  # 17 = wdExportFormatPDF
    $document.Close($false)
} finally {
    $word.Quit()
}
Write-Host "PDF written: $pdf"
