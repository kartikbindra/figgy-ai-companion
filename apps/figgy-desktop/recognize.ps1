$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

try {
    Add-Type -AssemblyName System.Speech
    $settings = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
    $recognizer = $installed | Where-Object { $_.Culture.Name -eq 'en-US' } | Select-Object -First 1
    if (-not $recognizer) {
        $recognizer = $installed | Where-Object { $_.Culture.TwoLetterISOLanguageName -eq 'en' } | Select-Object -First 1
    }
    if (-not $recognizer) { throw 'Install an English speech recognition language in Windows Settings.' }

    $engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($recognizer.Id)
    $audio = [IO.MemoryStream]::new([Convert]::FromBase64String($settings.audio), $false)
    try {
        $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
        $commands = [string[]]@($settings.commands)
        if ($commands.Length) {
            $choices = [System.Speech.Recognition.Choices]::new($commands)
            $builder = [System.Speech.Recognition.GrammarBuilder]::new($choices)
            $builder.Culture = $recognizer.Culture
            $grammar = [System.Speech.Recognition.Grammar]::new($builder)
            $grammar.Priority = 5
            $engine.LoadGrammar($grammar)
        }

        $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, 'Sixteen', 'Mono')
        $engine.SetInputToAudioStream($audio, $format)
        $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(1000)
        $engine.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(1200)
        $result = $engine.Recognize([TimeSpan]::FromSeconds(2))
        [Console]::WriteLine((@{text = [string]$result.Text; confidence = [double]$result.Confidence} | ConvertTo-Json -Compress))
    } finally {
        $engine.Dispose()
        $audio.Dispose()
    }
} catch {
    [Console]::WriteLine((@{error = $_.Exception.GetBaseException().Message} | ConvertTo-Json -Compress))
    exit 1
}
