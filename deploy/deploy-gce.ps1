[CmdletBinding()]
param(
    [string]$ProjectId = "your-gcp-project-id",
    [string]$InstanceName = "gmail-ai-telegram-bot",
    [string]$Zone = "us-central1-a",
    [string]$RemoteDir = "/opt/gmail-ai-telegram-bot"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$stagingDir = "gmail-ai-telegram-bot-upload"

function Invoke-GCloud {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    & gcloud @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "gcloud failed with exit code ${LASTEXITCODE}: gcloud $($Arguments -join ' ')"
    }
}

Push-Location $projectRoot
try {
    Invoke-GCloud @("config", "set", "project", $ProjectId)
    Invoke-GCloud @("services", "enable", "compute.googleapis.com", "--project=$ProjectId")

    & gcloud compute instances describe $InstanceName --zone=$Zone --project=$ProjectId 1>$null 2>$null
    $instanceExists = ($LASTEXITCODE -eq 0)
    if (-not $instanceExists) {
        Invoke-GCloud @(
            "compute", "instances", "create", $InstanceName,
            "--project=$ProjectId",
            "--zone=$Zone",
            "--machine-type=e2-micro",
            "--image-family=ubuntu-2204-lts",
            "--image-project=ubuntu-os-cloud",
            "--boot-disk-size=30GB",
            "--boot-disk-type=pd-standard",
            "--metadata-from-file=startup-script=$PSScriptRoot/gce-startup.sh",
            "--scopes=https://www.googleapis.com/auth/cloud-platform",
            "--quiet"
        )
    }

    Write-Host "Waiting for Docker installation on $InstanceName..."
    $dockerReady = $false
    for ($attempt = 1; $attempt -le 30; $attempt++) {
        & gcloud compute ssh $InstanceName --zone=$Zone --project=$ProjectId --command="sudo docker version --format '{{.Server.Version}}'" 1>$null 2>$null
        if ($LASTEXITCODE -eq 0) {
            $dockerReady = $true
            break
        }
        Start-Sleep -Seconds 10
    }
    if (-not $dockerReady) {
        throw "Docker was not ready after 5 minutes. Inspect the VM startup log with gcloud compute ssh."
    }

    $sourceFiles = @(
        "Dockerfile",
        "docker-compose.yml",
        "pyproject.toml",
        "requirements.lock",
        ".env",
        "app"
    )
    $remoteHome = (& gcloud compute ssh $InstanceName --zone=$Zone --project=$ProjectId --command='printf "%s" "$HOME"' 2>$null | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($remoteHome) -or $remoteHome -notmatch '^/home/[A-Za-z0-9._-]+$') {
        throw "Could not determine the remote SSH user's home directory."
    }
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=mkdir -p $remoteHome/$stagingDir")
    $stagingTarget = "${InstanceName}:${remoteHome}/${stagingDir}/"
    $sourceTransfer = @("compute", "scp", "--recurse", "--project=$ProjectId", "--zone=$Zone") + $sourceFiles + @($stagingTarget)
    Invoke-GCloud $sourceTransfer
    Invoke-GCloud @("compute", "scp", "--recurse", "--project=$ProjectId", "--zone=$Zone", "credentials", $stagingTarget)
    Invoke-GCloud @("compute", "scp", "--recurse", "--project=$ProjectId", "--zone=$Zone", "data", $stagingTarget)

    $remoteCommand = @'
set -Eeuo pipefail
staging="$HOME/gmail-ai-telegram-bot-upload"
sudo install -d -m 0750 /opt/gmail-ai-telegram-bot/data /opt/gmail-ai-telegram-bot/credentials
sudo cp -a "$staging/." /opt/gmail-ai-telegram-bot/
rm -rf "$staging"
cd /opt/gmail-ai-telegram-bot
sudo chown -R 10001:10001 data credentials
sudo chmod 600 .env credentials/*.json
sudo docker compose up -d --build --remove-orphans
sudo docker compose ps
'@
    $remoteCommand = ($remoteCommand -replace "`r?`n", "; ")
    Invoke-GCloud @("compute", "ssh", $InstanceName, "--project=$ProjectId", "--zone=$Zone", "--command=$remoteCommand")
    Write-Host "Deployment completed. The container is configured to restart automatically after VM reboots."
}
finally {
    Pop-Location
}
