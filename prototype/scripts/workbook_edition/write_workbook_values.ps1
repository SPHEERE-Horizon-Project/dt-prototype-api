param([Parameter(Mandatory)][string]$Workbook, [Parameter(Mandatory)][string]$Blocks, [Parameter(Mandatory)][string]$Log)
# Write planned constant values into a workbook through native Excel, recalculate fully and save.
# Blocks: JSON list of {sheet, row, col, values[]} (contiguous cells of one row). Formulas,
# formats, charts and validations are untouched; only the listed constant cells change.
$ErrorActionPreference = 'Stop'
$items = Get-Content -Raw -Encoding utf8 $Blocks | ConvertFrom-Json  # not $blocks: names are case-insensitive
$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false; $excel.DisplayAlerts = $false; $excel.AskToUpdateLinks = $false
$excel.EnableEvents = $false; $excel.ScreenUpdating = $false
function ChartCount($wb) { $n = $wb.Charts.Count; foreach ($ws in $wb.Worksheets) { $n += $ws.ChartObjects().Count }; return $n }
try {
  $wb = $excel.Workbooks.Open($Workbook, 0, $false)
  $chartsBefore = ChartCount $wb
  $excel.Calculation = -4135   # manual while writing
  $cells = 0
  foreach ($b in $items) {
    $ws = $wb.Worksheets.Item([string]$b.sheet)
    $k = $b.values.Count
    $arr = New-Object 'object[,]' 1, $k
    for ($i = 0; $i -lt $k; $i++) { $arr[0, $i] = $b.values[$i] }
    $r = [int]$b.row; $c = [int]$b.col
    $ws.Range($ws.Cells.Item($r, $c), $ws.Cells.Item($r, $c + $k - 1)).Value2 = $arr
    $cells += $k
  }
  $excel.Calculation = -4105   # automatic, as delivered
  $excel.CalculateFullRebuild()
  $errors = 0
  foreach ($ws in $wb.Worksheets) {
    try { $errors += $ws.UsedRange.SpecialCells(-4123, 16).Count } catch {}
    try { $errors += $ws.UsedRange.SpecialCells(2, 16).Count } catch {}
  }
  $wb.Save()
  $chartsAfter = ChartCount $wb
  $wb.Close($false)
  [pscustomobject]@{workbook = [IO.Path]::GetFileName($Workbook); cells_written = $cells; blocks = $items.Count;
    formula_error_cells_after_recalc = $errors; charts_before = $chartsBefore; charts_after = $chartsAfter;
    excel_version = $excel.Version} | ConvertTo-Json | Set-Content -Encoding utf8 $Log
  Write-Host ("{0}: {1} cells in {2} blocks, errors {3}, charts {4}->{5}" -f [IO.Path]::GetFileName($Workbook), $cells, $items.Count, $errors, $chartsBefore, $chartsAfter)
} finally { $excel.Quit(); [Runtime.InteropServices.Marshal]::ReleaseComObject($excel) | Out-Null }
