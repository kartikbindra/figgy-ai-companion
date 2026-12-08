param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('play', 'pause', 'next', 'previous', 'status')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-WinRt($Operation, [Type]$ResultType) {
    $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
    return $task.GetAwaiter().GetResult()
}

$manager = Wait-WinRt ($managerType::RequestAsync()) $managerType
$spotify = $manager.GetSessions() | Where-Object {
    $_.SourceAppUserModelId -match '^(Spotify(\.exe)?|SpotifyAB\.SpotifyMusic_[^!]+!Spotify)$'
} | Select-Object -First 1
if ($null -eq $spotify) {
    Write-Output 'no-session'
    exit
}
if ($Action -eq 'status') {
    Write-Output 'ok'
    exit
}

$operation = switch ($Action) {
    'play' { $spotify.TryPlayAsync() }
    'pause' { $spotify.TryPauseAsync() }
    'next' { $spotify.TrySkipNextAsync() }
    'previous' { $spotify.TrySkipPreviousAsync() }
}
if (Wait-WinRt $operation ([bool])) {
    Write-Output 'ok'
} else {
    Write-Output 'unavailable'
}
