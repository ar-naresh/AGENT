param([switch]$Dictate,[switch]$SelfTest,[int]$OwnerPid=0)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::new()
try {
    $wake = [System.Speech.Recognition.GrammarBuilder]::new()
    $wake.Culture = $recognizer.RecognizerInfo.Culture
    $wake.Append([System.Speech.Recognition.Choices]::new([string[]]@('Jarvis','Hey Jarvis','Jarvis stop','Jarvis pause')))
    $grammar = [System.Speech.Recognition.Grammar]::new($wake)
    $dictation = [System.Speech.Recognition.DictationGrammar]::new()
    $dictation.Enabled = $false
    $recognizer.LoadGrammar($grammar)
    $recognizer.LoadGrammar($dictation)
    if ($SelfTest) {
        $stream=[IO.MemoryStream]::new()
        $voice=[System.Speech.Synthesis.SpeechSynthesizer]::new()
        $voice.SetOutputToWaveStream($stream)
        $voice.Speak("Hey Jarvis")
        $voice.SetOutputToNull()
        $voice.Dispose()
        $stream.Position=0
        $recognizer.SetInputToWaveStream($stream)
    } else { $recognizer.SetInputToDefaultAudioDevice() }
    function Publish-VoiceEvent($kind,$text) {
        [Console]::WriteLine((@{kind=$kind;text=$text}|ConvertTo-Json -Compress))
    }
    if ($Dictate) {
        $grammar.Enabled=$false
        $dictation.Enabled=$true
        Publish-VoiceEvent "dictating" ""
        $said=$recognizer.Recognize([TimeSpan]::FromSeconds(9))
        if ($said -and $said.Confidence -ge 0.35) {
            Publish-VoiceEvent "transcript" $said.Text
        } else { Publish-VoiceEvent "miss" "" }
        $recognizer.SetInputToNull()
        Start-Sleep -Seconds 5
        return
    }
    Publish-VoiceEvent "ready" ""
    $deadline = [DateTime]::UtcNow.AddHours(2)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($OwnerPid -and !(Get-Process -Id $OwnerPid -ErrorAction SilentlyContinue)) { break }
        $heard = $recognizer.Recognize([TimeSpan]::FromSeconds(6))
        if ($SelfTest) {
            if (!$heard) { throw "No wake phrase recognized." }
            Publish-VoiceEvent "wake" $heard.Text
            break
        }
        if (!$heard -or $heard.Confidence -lt 0.69) { continue }
        if ($heard.Text -match '(stop|pause)$') { Publish-VoiceEvent "interrupt" ""; continue }
        Publish-VoiceEvent "wake" ""
        $grammar.Enabled=$false
        $dictation.Enabled=$true
        $utterance=$recognizer.Recognize([TimeSpan]::FromSeconds(8))
        $dictation.Enabled=$false
        $grammar.Enabled=$true
        if ($utterance -and $utterance.Confidence -ge 0.35) {
            Publish-VoiceEvent "transcript" $utterance.Text
        } else { Publish-VoiceEvent "miss" "" }
    }
} finally { $recognizer.Dispose() }
