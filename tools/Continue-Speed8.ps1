$ErrorActionPreference='Stop'
$Root=Split-Path -Parent $PSScriptRoot
$Python=(Get-Command python -ErrorAction Stop).Source
$Runtime=((Get-Command pdftoppm -ErrorAction Stop).Source -split '\\dependencies\\')[0]
$Pillow=Join-Path $Runtime 'dependencies\python\python.exe'
$Lock=Join-Path $Root 'migration\run-lock.json'
$Log=Join-Path $Root 'migration\conversion-run.log'
if(Test-Path -LiteralPath $Lock) {
    $record=Get-Content -LiteralPath $Lock -Raw | ConvertFrom-Json
    $last=(Get-Item -LiteralPath $Lock).LastWriteTime
    foreach($name in @('progress.json','conversion-run.log')) {
        $path=Join-Path $Root "migration\$name"
        if(Test-Path -LiteralPath $path) {$t=(Get-Item -LiteralPath $path).LastWriteTime; if($t -gt $last){$last=$t}}
    }
    if((Get-Date)-$last -lt [timespan]::FromMinutes(5)){throw 'Recent checkpoint: do not launch a second conversion. Wait at least five minutes and check the log.'}
    # Require successful system-wide process visibility when recovering an abandoned lock.
    $all=Get-CimInstance Win32_Process -ErrorAction Stop
    $active=@($all | Where-Object { $_.ProcessId -eq $record.pid -or ($_.CommandLine -and $_.CommandLine.Contains($Root) -and ($_.CommandLine.Contains('convert_speed8.py') -or $_.CommandLine.Contains('encode_speed8_board.py'))) })
    if($active.Count -gt 0){throw 'Recorded or related conversion process exists; refusing to start a duplicate.'}
    $archive=Join-Path $Root ('migration\run-lock-interrupted-'+(Get-Date -Format 'yyyyMMdd-HHmmssfff')+'.json')
    Move-Item -LiteralPath $Lock -Destination $archive -ErrorAction Stop
    Add-Content -LiteralPath $Log -Value ('RESUME '+(Get-Date -Format o))
}
& $Python -B -u (Join-Path $PSScriptRoot 'convert_speed8.py') --pillow $Pillow --workers 8 2>&1 | Tee-Object -FilePath $Log -Append
exit $LASTEXITCODE
