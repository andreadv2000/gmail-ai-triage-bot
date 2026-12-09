[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet("local-start", "local-stop", "server-start", "server-stop", "status")]
    [string]$Command = "status",
    [string]$ProjectId = "your-gcp-project-id",
    [string]$InstanceName = "gmail-ai-telegram-bot",
    [string]$Zone = "us-central1-a",
    [string]$RemoteDir = "/opt/gmail-ai-telegram-bot"
)

$ErrorActionPreference = "Stop"
$taskName = "Gmail AI Telegram Bot"
$projectRoot = Split-Path -Parent $PSScriptRoot
$stagingName = "gmail-ai-telegram-bot-switch-$([guid]::NewGuid().ToString('N'))"

function Invoke-GCloud {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    & gcloud @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "gcloud failed with exit code ${LASTEXITCODE}: gcloud $($Arguments -join ' ')"
    }
}

function Get-TaskState {
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($null -eq $task) { return "NotFound" }
    return [string]$task.State
}

function Stop-LocalBot {
    $state = Get-TaskState
    if ($state -eq "Running") {
        Stop-ScheduledTask -TaskName $taskName
        for ($attempt = 1; $attempt -le 20; $attempt++) {
            if ((Get-TaskState) -ne "Running") { break }
            Start-Sleep -Seconds 1
        }
    }
    Disable-ScheduledTask -TaskName $taskName | Out-Null
}

function Start-LocalBot {
    Enable-ScheduledTask -TaskName $taskName | Out-Null
    Start-ScheduledTask -TaskName $taskName
    for ($attempt = 1; $attempt -le 10; $attempt++) {
        if ((Get-TaskState) -eq "Running") { return }
        Start-Sleep -Seconds 1
    }
    throw "The local scheduled task did not enter the Running state."
}

function Get-VmStatus {
    $status = & gcloud compute instances describe $InstanceName --zone=$Zone --project=$ProjectId --format="value(status)" 2>$null
    if ($LASTEXITCODE -ne 0) { return "NotFound" }
    return [string]$status
}

function Start-Vm {
    if ((Get-VmStatus) -ne "RUNNING") {
        Invoke-GCloud @("compute", "instances", "start", $InstanceName, "--zone=$Zone", "--project=$ProjectId", "--quiet")
    }
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        if ((Get-VmStatus) -eq "RUNNING") { return }
        Start-Sleep -Seconds 5
    }
    throw "The Google Cloud VM did not reach RUNNING state."
}

function Wait-RemoteDocker {
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        & gcloud compute ssh $InstanceName --zone=$Zone --project=$ProjectId --command="sudo docker version --format '{{.Server.Version}}'" 1>$null 2>$null
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep -Seconds 5
    }
    throw "Docker was not reachable on the Google Cloud VM."
}

function Get-RemoteHome {
    $remoteHome = (& gcloud compute ssh $InstanceName --zone=$Zone --project=$ProjectId --command='printf "%s" "$HOME"' 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $remoteHome -notmatch '^/home/[A-Za-z0-9._-]+$') {
        throw "Could not determine the remote SSH user's home directory."
    }
    return $remoteHome
}

function Sync-LocalStateToServer {
    $remoteHome = Get-RemoteHome
    $stagingPath = "$remoteHome/$stagingName"
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=mkdir -p $stagingPath")
    $target = "${InstanceName}:${stagingPath}/"
    Invoke-GCloud @("compute", "scp", "--recurse", "--project=$ProjectId", "--zone=$Zone", "data", $target)
    $remoteCommand = @"
set -Eeuo pipefail
sudo install -d -m 0750 $RemoteDir/data
sudo cp -a $stagingPath/data/. $RemoteDir/data/
sudo chown -R 10001:10001 $RemoteDir/data
rm -rf $stagingPath
"@
    $remoteCommand = ($remoteCommand -replace "`r?`n", "; ")
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=$remoteCommand")
}

function Sync-ServerStateToLocal {
    $remoteHome = Get-RemoteHome
    $stagingPath = "$remoteHome/$stagingName"
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=mkdir -p $stagingPath/data; sudo cp -a $RemoteDir/data/. $stagingPath/data/; sudo chown -R `$USER:`$USER $stagingPath/data")
    $localStage = Join-Path $projectRoot $stagingName
    New-Item -ItemType Directory -Path $localStage -Force | Out-Null
    try {
        Invoke-GCloud @("compute", "scp", "--recurse", "--project=$ProjectId", "--zone=$Zone", "${InstanceName}:${stagingPath}/data", $localStage)
        $backupPath = Join-Path $projectRoot "data-backup-$([DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss'))"
        Move-Item -Path (Join-Path $projectRoot "data") -Destination $backupPath
        Move-Item -Path (Join-Path $localStage "data") -Destination (Join-Path $projectRoot "data")
        Write-Host "Previous local state backed up to $backupPath"
    }
    finally {
        Remove-Item -LiteralPath $localStage -Recurse -Force -ErrorAction SilentlyContinue
        $cleanup = "rm -rf $stagingPath"
        Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=$cleanup")
    }
}

function Start-Server {
    Stop-LocalBot
    try {
        Start-Vm
        Wait-RemoteDocker
        Sync-LocalStateToServer
        Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=cd $RemoteDir; sudo docker compose up -d --build --remove-orphans; sudo docker compose ps")
    }
    catch {
        Start-LocalBot
        throw
    }
}

function Start-LocalMode {
    try {
        Stop-Server
    }
    catch {
        if ((Get-TaskState) -ne "Running") { Start-LocalBot }
        throw
    }
    if ((Get-TaskState) -ne "Running") { Start-LocalBot }
}

function Stop-Server {
    if ((Get-VmStatus) -ne "RUNNING") { return }
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=cd $RemoteDir; sudo docker compose down")
    Sync-ServerStateToLocal
    Invoke-GCloud @("compute", "instances", "stop", $InstanceName, "--zone=$Zone", "--project=$ProjectId", "--quiet")
}

Push-Location $projectRoot
try {
    switch ($Command) {
        "local-start" { Start-LocalMode }
        "local-stop" { Stop-LocalBot }
        "server-start" { Start-Server }
        "server-stop" { Stop-Server }
        "status" {
            Write-Host "Local task: $(Get-TaskState)"
            Write-Host "Google VM: $(Get-VmStatus)"
            if ((Get-VmStatus) -eq "RUNNING") {
                & gcloud compute ssh $InstanceName --zone=$Zone --project=$ProjectId --command="cd $RemoteDir; sudo docker compose ps" 2>$null
            }
        }
    }
}
finally {
    Pop-Location
}
