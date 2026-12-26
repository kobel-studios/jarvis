param(
    [int]$Limit = 12
)

Add-Type -AssemblyName UIAutomationClient
$root = [System.Windows.Automation.AutomationElement]::RootElement
$wcond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Window
)
$wins = @($root.FindAll([System.Windows.Automation.TreeScope]::Children, $wcond))
$d = $wins | Where-Object { $_.Current.Name -like '* - Discord' -or $_.Current.Name -eq 'Discord' } | Select-Object -First 1
if (-not $d) {
    $d = $wins | Where-Object { $_.Current.Name -like '*Discord*' } | Select-Object -First 1
}
if (-not $d) {
    Write-Output "Discord window not found."
    exit 0
}

Write-Output ("Window: " + $d.Current.Name)
$lcond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::List
)
$lists = @($d.FindAll([System.Windows.Automation.TreeScope]::Descendants, $lcond))
$msgList = $lists | Where-Object { $_.Current.Name -like 'Messages in*' } | Select-Object -First 1
if (-not $msgList) {
    Write-Output "No open Discord message list found."
    exit 0
}

Write-Output ("Channel: " + $msgList.Current.Name)
$icond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::ListItem
)
$tcond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Text
)
$items = @($msgList.FindAll([System.Windows.Automation.TreeScope]::Children, $icond))
$slice = $items | Select-Object -Last $Limit
foreach ($item in $slice) {
    $texts = @($item.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tcond)) |
        ForEach-Object { $_.Current.Name } |
        Where-Object { $_ -and $_.Trim().Length -gt 0 }
    if ($texts.Count -gt 0) {
        $line = ($texts -join " ") -replace '\s*:thumbsup:.*$', '' -replace '\s*Add Reaction.*$', '' -replace '\s*Click to react.*$', ''
        $line = $line.Trim()
        if ($line.Length -gt 0) {
            Write-Output ("- " + $line)
        }
    }
}
