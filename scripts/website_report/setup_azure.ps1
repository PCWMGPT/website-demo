<#
One-time setup for the weekly website report (.github/workflows/website-report.yml).
Run in Azure Cloud Shell (PowerShell), signed in as a Microsoft 365 / Entra admin. Safe to run again.

What it does:
  1. Creates the app registration "PCWM Website Report" (no password): Azure trusts only this repository's main-branch
     workflow runs (GitHub OIDC federated credential).
  2. Exchange: the app may send ONLY as the Client Services mailbox (application access policy). Done before step 3,
     so the app never has a moment where it could send as anyone.
  3. Grants the app Microsoft Graph Mail.Send (application), with admin consent for that permission only.
  4. A private Azure Storage container for the daily numbers (this GitHub repository is public, so they cannot live
     there), and the app may read/write only that container.
  5. Saves the five GitHub secrets the workflow needs (with the GitHub CLI), or prints them for you to add by hand.
#>

# ---------------------------------------------------------------- settings
$Sender        = "clientservices@pointercreek.com"        # the report is sent from this mailbox
$Repo          = "PCWMGPT/website-demo"
$ResourceGroup = "pointercreek-production"                 # where the storage account goes
$AppName       = "PCWM Website Report"
$Container     = "website-report"
# ----------------------------------------------------------------

$ErrorActionPreference = "Stop"
$GroupAlias = "pcwmgpt-report-senders"    # hidden mail-enabled security group holding only the sender mailbox
$Domain     = $Sender.Split("@")[1]
$GraphAppId = "00000003-0000-0000-c000-000000000000"
$Subject    = "repo:${Repo}:ref:refs/heads/main"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Ok($text) { Write-Host "   $text" -ForegroundColor Green }

# ================================================================ 1. App registration, no password
Step "App registration '$AppName'"
$tenantId = az account show --query tenantId -o tsv
$appId = az ad app list --display-name $AppName --query "[0].appId" -o tsv
if (-not $appId) {
    $appId = az ad app create --display-name $AppName --sign-in-audience AzureADMyOrg --query appId -o tsv
    Ok "created ($appId)"
} else { Ok "exists ($appId)" }
$spId = az ad sp list --filter "appId eq '$appId'" --query "[0].id" -o tsv
if (-not $spId) { $spId = az ad sp create --id $appId --query id -o tsv; Ok "service principal created" }

$fics = az ad app federated-credential list --id $appId | ConvertFrom-Json
if (-not ($fics | Where-Object { $_.subject -eq $Subject })) {
    $fic = @{ name = "github-website-demo-main"; issuer = "https://token.actions.githubusercontent.com"; subject = $Subject
              audiences = @("api://AzureADTokenExchange"); description = "Weekly website report workflow, main branch only" } | ConvertTo-Json -Compress
    $file = New-TemporaryFile; Set-Content -Path $file -Value $fic
    az ad app federated-credential create --id $appId --parameters "@$file" --only-show-errors | Out-Null
    Remove-Item $file
    Ok "trusts GitHub workflow runs from $Subject (no password)"
} else { Ok "already trusts $Subject" }

# ================================================================ 2. Exchange: only the Client Services mailbox
Step "Exchange: limit sending to $Sender"
if (-not (Get-Module -ListAvailable ExchangeOnlineManagement)) { Install-Module ExchangeOnlineManagement -Scope CurrentUser -Force }
Import-Module ExchangeOnlineManagement
Connect-ExchangeOnline -ShowBanner:$false
$mailbox = Get-Mailbox -Identity $Sender -ErrorAction SilentlyContinue
if (-not $mailbox) { throw "No mailbox $Sender." }
$group = Get-DistributionGroup -Identity "$GroupAlias@$Domain" -ErrorAction SilentlyContinue
if (-not $group) {
    $group = New-DistributionGroup -Name "PCWM report senders" -Alias $GroupAlias -PrimarySmtpAddress "$GroupAlias@$Domain" `
             -Type Security -Members $Sender -MemberDepartRestriction Closed -MemberJoinRestriction Closed
    Set-DistributionGroup -Identity $group.Identity -HiddenFromAddressListsEnabled $true -RequireSenderAuthenticationEnabled $true
    Ok "created hidden group $GroupAlias@$Domain with $Sender"
} elseif (-not (Get-DistributionGroupMember -Identity $group.Identity | Where-Object { $_.PrimarySmtpAddress -eq $mailbox.PrimarySmtpAddress })) {
    Add-DistributionGroupMember -Identity $group.Identity -Member $Sender
    Ok "added $Sender to $GroupAlias@$Domain"
} else { Ok "group $GroupAlias@$Domain holds $Sender" }
$policy = Get-ApplicationAccessPolicy -ErrorAction SilentlyContinue | Where-Object { $_.AppId -eq $appId }
if (-not $policy) {
    New-ApplicationAccessPolicy -AppId $appId -PolicyScopeGroupId "$GroupAlias@$Domain" -AccessRight RestrictAccess `
        -Description "Website report may send only as $Sender" | Out-Null
    Ok "policy created: the app can only send as $Sender"
} else { Ok "policy exists ($($policy.AccessRight) $($policy.ScopeName))" }

# ================================================================ 3. Graph Mail.Send, consented alone
Step "Microsoft Graph: Mail.Send (application)"
$graphSp = az ad sp show --id $GraphAppId | ConvertFrom-Json
$role = $graphSp.appRoles | Where-Object { $_.value -eq "Mail.Send" -and $_.allowedMemberTypes -contains "Application" }
$required = az ad app show --id $appId --query "requiredResourceAccess[?resourceAppId=='$GraphAppId'].resourceAccess[].id" -o tsv
if ($required -notcontains $role.id) {
    az ad app permission add --id $appId --api $GraphAppId --api-permissions "$($role.id)=Role" --only-show-errors | Out-Null
}
$assigned = az rest --method GET --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$spId/appRoleAssignments" | ConvertFrom-Json
if (-not ($assigned.value | Where-Object { $_.appRoleId -eq $role.id -and $_.resourceId -eq $graphSp.id })) {
    $file = New-TemporaryFile
    Set-Content -Path $file -Value (@{ principalId = $spId; resourceId = $graphSp.id; appRoleId = $role.id } | ConvertTo-Json -Compress)
    az rest --method POST --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$spId/appRoleAssignments" `
        --headers "Content-Type=application/json" --body "@$file" | Out-Null
    Remove-Item $file
    Ok "granted with admin consent"
} else { Ok "already granted" }

# ================================================================ 4. Private storage for the daily numbers
Step "Azure Storage (private) for the daily numbers"
$sub = (az account show --query id -o tsv).Replace("-", "")
$account = az storage account list -g $ResourceGroup --query "[?tags.purpose=='website-report'].name | [0]" -o tsv
if (-not $account) {
    $account = "pcwmwebreport" + $sub.Substring(0, 8)
    $location = az group show -n $ResourceGroup --query location -o tsv
    az storage account create -n $account -g $ResourceGroup -l $location --sku Standard_LRS --kind StorageV2 `
        --min-tls-version TLS1_2 --allow-blob-public-access false --allow-shared-key-access false --https-only true `
        --tags purpose=website-report --only-show-errors | Out-Null
    Ok "created storage account $account"
} else { Ok "storage account $account" }
az storage container-rm create --storage-account $account -g $ResourceGroup -n $Container --public-access off --only-show-errors | Out-Null
$accountId = az storage account show -n $account -g $ResourceGroup --query id -o tsv
$scope = "$accountId/blobServices/default/containers/$Container"
$hasRole = az role assignment list --assignee $spId --scope $scope --role "Storage Blob Data Contributor" --query "[0].id" -o tsv
if (-not $hasRole) {
    az role assignment create --assignee-object-id $spId --assignee-principal-type ServicePrincipal `
        --role "Storage Blob Data Contributor" --scope $scope --only-show-errors | Out-Null
    Ok "the app can read/write only the '$Container' container"
} else { Ok "the app already has access to '$Container'" }

# ================================================================ check
Step "Checking the mail restriction (a new policy can take 30-60 minutes to apply)"
Test-ApplicationAccessPolicy -Identity $Sender -AppId $appId | Format-List Mailbox, AccessCheckResult
$other = Get-Mailbox -ResultSize 5 | Where-Object { $_.PrimarySmtpAddress -ne $mailbox.PrimarySmtpAddress } | Select-Object -First 1
if ($other) { Test-ApplicationAccessPolicy -Identity $other.PrimarySmtpAddress -AppId $appId | Format-List Mailbox, AccessCheckResult }
Write-Host "   Expect Granted for $Sender and Denied for the other mailbox." -ForegroundColor Cyan
Disconnect-ExchangeOnline -Confirm:$false

# ================================================================ 5. GitHub secrets
Step "GitHub secrets for $Repo"
$Recipients = Read-Host "Who gets the weekly email? Addresses separated by commas (kept as a secret, not in this public repo)"
$token = Read-Host "Paste the Clarity API token (Clarity > Settings > Data Export), then press Enter. Nothing shows while you paste" -AsSecureString
$clarity = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($token))
$secrets = [ordered]@{ REPORT_TENANT_ID = $tenantId; REPORT_CLIENT_ID = $appId; REPORT_STORAGE_ACCOUNT = $account }
if ($Recipients) { $secrets["REPORT_RECIPIENTS"] = $Recipients } else { Write-Host "   No recipients entered: add REPORT_RECIPIENTS by hand." -ForegroundColor Yellow }
if ($clarity) { $secrets["CLARITY_API_TOKEN"] = $clarity } else { Write-Host "   No Clarity token entered: add CLARITY_API_TOKEN by hand." -ForegroundColor Yellow }

$gh = Get-Command gh -ErrorAction SilentlyContinue
if ($gh) {
    gh auth status 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        if ((Read-Host "Sign in to GitHub now so the secrets are saved for you? (yes/no)") -eq "yes") {
            gh auth login --hostname github.com --git-protocol https --web
        }
    }
    gh auth status 2>$null | Out-Null
}
if ($gh -and $LASTEXITCODE -eq 0) {
    foreach ($name in $secrets.Keys) {
        gh secret set $name --repo $Repo --body $secrets[$name]
        if ($LASTEXITCODE -ne 0) { throw "Could not save $name (you need admin rights on $Repo)." }
        Ok "saved $name"
    }
} else {
    Write-Host "`nAdd these at https://github.com/$Repo/settings/secrets/actions (New repository secret):" -ForegroundColor Yellow
    foreach ($name in $secrets.Keys) {
        if ($name -eq "CLARITY_API_TOKEN") { Write-Host "   CLARITY_API_TOKEN = (the Clarity token)" } else { Write-Host "   $name = $($secrets[$name])" }
    }
}
Remove-Variable clarity, token -ErrorAction SilentlyContinue
Write-Host "`nDone. Then: GitHub > $Repo > Actions > Weekly website report > Run workflow (test-email)." -ForegroundColor Green
