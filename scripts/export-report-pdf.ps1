# Refreshes the table of contents of docs/rapport/Market-Hardware-Rapport.docx and exports it to PDF with Microsoft
# Word, and exports docs/rapport/Market-Hardware-Soutenance.pptx to PDF with PowerPoint when it exists.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$docx = Join-Path $root 'docs\rapport\Market-Hardware-Rapport.docx'
$pdf = Join-Path $root 'docs\rapport\Market-Hardware-Rapport.pdf'
$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {
    $document = $word.Documents.Open($docx)
    foreach ($toc in $document.TablesOfContents) { $toc.Update() }
    $document.Fields.Update() | Out-Null
    $document.Save()
    $document.ExportAsFixedFormat([string]$pdf, 17)  # 17 = wdExportFormatPDF
    Write-Host "Pages: $($document.ComputeStatistics(2))"
    $document.Close($false)
} finally {
    $word.Quit()
}
Write-Host "PDF written: $pdf"

$pptx = Join-Path $root 'docs\rapport\Market-Hardware-Soutenance.pptx'
if (Test-Path $pptx) {
    $slidesPdf = Join-Path $root 'docs\rapport\Market-Hardware-Soutenance.pdf'
    $powerpoint = New-Object -ComObject PowerPoint.Application
    try {
        $presentation = $powerpoint.Presentations.Open($pptx, $true, $false, $false)
        $presentation.SaveAs($slidesPdf, 32)  # 32 = ppSaveAsPDF
        $presentation.Close()
    } finally {
        $powerpoint.Quit()
    }
    Write-Host "PDF written: $slidesPdf"
}
