param([switch]$Dictate,[switch]$SelfTest,[switch]$Diagnose,[string]$Language="",[int]$OwnerPid=0)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech

function Publish-VoiceEvent($kind, $text, $extra = @{}) {
    $payload = @{ kind = $kind; text = $text }
    foreach ($entry in $extra.GetEnumerator()) {
        $payload[$entry.Key] = $entry.Value
    }
    [Console]::WriteLine(($payload | ConvertTo-Json -Compress))
}

function Get-CaptureDevices {
    try {
        Add-Type -Namespace PavilionAudio -Name WinMM -MemberDefinition @"
[StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
public struct WAVEINCAPS {
    public ushort wMid;
    public ushort wPid;
    public uint vDriverVersion;
    [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
    public string szPname;
    public uint dwFormats;
    public ushort wChannels;
    public ushort wReserved1;
}
[DllImport("winmm.dll")]
public static extern uint waveInGetNumDevs();
[DllImport("winmm.dll", CharSet = CharSet.Unicode)]
public static extern uint waveInGetDevCaps(IntPtr uDeviceID, ref WAVEINCAPS pwic, uint cbwic);
"@ -ErrorAction Stop
        $count = [PavilionAudio.WinMM]::waveInGetNumDevs()
        $names = New-Object System.Collections.Generic.List[string]
        for ($i = 0; $i -lt $count; $i++) {
            $caps = New-Object PavilionAudio.WinMM+WAVEINCAPS
            $size = [System.Runtime.InteropServices.Marshal]::SizeOf([type][PavilionAudio.WinMM+WAVEINCAPS])
            if ([PavilionAudio.WinMM]::waveInGetDevCaps([IntPtr]$i, [ref]$caps, [uint32]$size) -eq 0 -and $caps.szPname) {
                $names.Add($caps.szPname.Trim())
            }
        }
        return $names.ToArray()
    } catch {
        return @()
    }
}

$installed = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers())
if (-not $installed.Count) {
    Publish-VoiceEvent "error" "No Windows Speech Recognition language pack is installed. Install an English speech pack in Windows Settings -> Time & language -> Speech." @{ code = "no_recognizer" }
    exit 0
}

$selectedInfo = $null
$langTag = ($Language | ForEach-Object { $_.Trim() })
if ($langTag -and $langTag -ne "auto") {
    $selectedInfo = $installed | Where-Object { $_.Culture.Name -ieq $langTag } | Select-Object -First 1
    if (-not $selectedInfo) {
        $prefix = $langTag.Split("-")[0]
        $selectedInfo = $installed | Where-Object { $_.Culture.TwoLetterISOLanguageName -ieq $prefix } | Select-Object -First 1
    }
    if (-not $selectedInfo) {
        $avail = ($installed | ForEach-Object { $_.Culture.Name }) -join ", "
        Publish-VoiceEvent "error" "Windows Speech Recognition does not have a recognizer for '$langTag'. Installed: $avail." @{
            code = "language_unavailable"
            recognizers = @($installed | ForEach-Object { @{ name = $_.Name; culture = $_.Culture.Name; description = $_.Description } })
        }
        exit 0
    }
} else {
    $current = [System.Globalization.CultureInfo]::CurrentCulture
    $selectedInfo = $installed | Where-Object { $_.Culture.Name -eq $current.Name } | Select-Object -First 1
    if (-not $selectedInfo) {
        $selectedInfo = $installed | Where-Object { $_.Culture.TwoLetterISOLanguageName -eq $current.TwoLetterISOLanguageName } | Select-Object -First 1
    }
    if (-not $selectedInfo) {
        $selectedInfo = $installed | Where-Object { $_.Culture.Name -eq "en-US" } | Select-Object -First 1
    }
    if (-not $selectedInfo) {
        $selectedInfo = $installed | Where-Object { $_.Culture.TwoLetterISOLanguageName -eq "en" } | Select-Object -First 1
    }
    if (-not $selectedInfo) {
        $selectedInfo = $installed[0]
    }
}

$devices = [string[]]@(Get-CaptureDevices)
if (-not $SelfTest -and $devices.Count -eq 0) {
    Publish-VoiceEvent "error" "No Windows microphone was found. Connect or enable an input device and allow microphone access." @{
        code = "no_microphone"
        language = $selectedInfo.Culture.Name
    }
    exit 0
}

$recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::new($selectedInfo)
try {
    $recognizer.InitialSilenceTimeout = [TimeSpan]::FromSeconds(7)
    $recognizer.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(450)
    $recognizer.EndSilenceTimeoutAmbiguous = [TimeSpan]::FromMilliseconds(750)
    $recognizer.BabbleTimeout = [TimeSpan]::FromSeconds(8)

    $wakeChoices = [System.Speech.Recognition.Choices]::new([string[]]@('Demon','Hey Demon','Demon stop','Demon pause','Jarvis','Hey Jarvis','Jarvis stop','Jarvis pause'))
    $wake = [System.Speech.Recognition.GrammarBuilder]::new()
    $wake.Culture = $recognizer.RecognizerInfo.Culture
    $wake.Append($wakeChoices)
    $grammar = [System.Speech.Recognition.Grammar]::new($wake)
    $grammar.Name = "wake"

    $inlineBuilder = [System.Speech.Recognition.GrammarBuilder]::new()
    $inlineBuilder.Culture = $recognizer.RecognizerInfo.Culture
    $inlineBuilder.Append([System.Speech.Recognition.Choices]::new([string[]]@('Hey Demon','Demon','Hey Jarvis','Jarvis')))
    $inlineBuilder.AppendDictation()
    $inlineGrammar = [System.Speech.Recognition.Grammar]::new($inlineBuilder)
    $inlineGrammar.Name = "inline"

    $dictation = [System.Speech.Recognition.DictationGrammar]::new()
    $dictation.Name = "dictation"
    $dictation.Enabled = $false

    $recognizer.LoadGrammar($grammar)
    $recognizer.LoadGrammar($inlineGrammar)
    $recognizer.LoadGrammar($dictation)

    if ($SelfTest) {
        $stream = [IO.MemoryStream]::new()
        $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
        $voice.SetOutputToWaveStream($stream)
        $voice.Speak("Hey Jarvis")
        $voice.SetOutputToNull()
        $voice.Dispose()
        $stream.Position = 0
        $recognizer.SetInputToWaveStream($stream)
    } else {
        try {
            $recognizer.SetInputToDefaultAudioDevice()
        } catch {
            Publish-VoiceEvent "error" "Windows could not open the default microphone. Check Windows microphone privacy permissions and sound input settings." @{
                code = "microphone_unavailable"
                devices = $devices
                language = $recognizer.RecognizerInfo.Culture.Name
            }
            return
        }
    }

    if ($Diagnose) {
        $inlineGrammar.Enabled = $false
        $grammar.Enabled = $true
        $subDetect = Register-ObjectEvent -InputObject $recognizer -EventName SpeechDetected -SourceIdentifier "diag-detect"
        $peak = 0
        $speechDetected = $false
        try {
            $recognizer.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
            for ($i = 0; $i -lt 25; $i++) {
                $peak = [Math]::Max($peak, [int]$recognizer.AudioLevel)
                while ($ev = Get-Event -SourceIdentifier "diag-detect" -ErrorAction SilentlyContinue | Select-Object -First 1) {
                    $speechDetected = $true
                    Remove-Event -EventIdentifier $ev.EventIdentifier
                }
                Start-Sleep -Milliseconds 100
            }
            $recognizer.RecognizeAsyncCancel()
        } finally {
            Unregister-Event -SourceIdentifier "diag-detect" -ErrorAction SilentlyContinue
            Get-Event | Remove-Event -ErrorAction SilentlyContinue
        }
        $guidance = if ($peak -eq 0) {
            "Microphone opened ($($devices[0])), but peak level was 0/100 during the check. Verify the mic is unmuted and speak or check Windows Sound input levels."
        } elseif ($peak -lt 8) {
            "Low microphone signal (peak $peak/100) on $($devices[0]). Raise microphone input level/boost or move closer to the mic."
        } else {
            "Microphone '$($devices[0])' (peak $peak/100) and speech recognizer $($recognizer.RecognizerInfo.Culture.Name) are ready."
        }
        Publish-VoiceEvent "diagnostic" $guidance @{
            ok = $true
            code = if ($peak -eq 0) { "no_signal" } elseif ($peak -lt 8) { "low_signal" } else { "ok" }
            language = $recognizer.RecognizerInfo.Culture.Name
            recognizer = $recognizer.RecognizerInfo.Name
            recognizers = @($installed | ForEach-Object { @{ name = $_.Name; culture = $_.Culture.Name; description = $_.Description } })
            devices = $devices
            default_device = if ($devices.Count) { $devices[0] } else { "" }
            peak_level = $peak
            speech_detected = $speechDetected
        }
        return
    }

    if ($Dictate) {
        $grammar.Enabled = $false
        $inlineGrammar.Enabled = $false
        $dictation.Enabled = $true
        $subDetect = Register-ObjectEvent -InputObject $recognizer -EventName SpeechDetected -SourceIdentifier "dict-detect"
        $subRec = Register-ObjectEvent -InputObject $recognizer -EventName SpeechRecognized -SourceIdentifier "dict-rec"
        $subRej = Register-ObjectEvent -InputObject $recognizer -EventName SpeechRecognitionRejected -SourceIdentifier "dict-rej"
        $peak = 0
        $speechDetected = $false
        $best = $null
        $rejected = $false
        try {
            Publish-VoiceEvent "dictating" "" @{ language = $recognizer.RecognizerInfo.Culture.Name; device = if ($devices.Count) { $devices[0] } else { "" } }
            $recognizer.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Single)
            $deadline = [DateTime]::UtcNow.AddSeconds(9)
            while ([DateTime]::UtcNow -lt $deadline) {
                if ($OwnerPid -and !(Get-Process -Id $OwnerPid -ErrorAction SilentlyContinue)) { break }
                $peak = [Math]::Max($peak, [int]$recognizer.AudioLevel)
                $ev = Wait-Event -Timeout 1
                if (-not $ev) { continue }
                $sid = $ev.SourceIdentifier
                $arg = $ev.SourceEventArgs
                Remove-Event -EventIdentifier $ev.EventIdentifier
                if ($sid -eq "dict-detect") { $speechDetected = $true }
                elseif ($sid -eq "dict-rec") { $best = $arg.Result; break }
                elseif ($sid -eq "dict-rej") { $rejected = $true; $best = $arg.Result; break }
            }
            $recognizer.RecognizeAsyncCancel()
        } finally {
            foreach ($sid in @("dict-detect", "dict-rec", "dict-rej")) {
                Unregister-Event -SourceIdentifier $sid -ErrorAction SilentlyContinue
            }
            Get-Event | Remove-Event -ErrorAction SilentlyContinue
        }
        if ($best -and -not $rejected -and $best.Confidence -ge 0.30 -and $best.Text.Trim()) {
            Publish-VoiceEvent "transcript" $best.Text @{ confidence = [Math]::Round($best.Confidence, 3); peak_level = $peak }
        } else {
            $detail = if ($peak -eq 0 -and -not $speechDetected) { "no_signal" }
                elseif ($peak -lt 6 -and -not $speechDetected) { "low_signal" }
                else { "low_confidence" }
            $hint = switch ($detail) {
                "no_signal" { "No microphone audio detected. Check mute, privacy settings, or run Test mic in Voice settings." }
                "low_signal" { "Microphone input was very quiet (peak $peak/100). Raise mic level or speak closer." }
                default { "Speech was unclear for $($recognizer.RecognizerInfo.Culture.Name). Speak clearly after clicking Dictate once." }
            }
            Publish-VoiceEvent "miss" $hint @{ detail = $detail; peak_level = $peak; language = $recognizer.RecognizerInfo.Culture.Name }
        }
        $recognizer.SetInputToNull()
        return
    }

    if ($SelfTest) {
        $inlineGrammar.Enabled = $false
        $heard = $recognizer.Recognize([TimeSpan]::FromSeconds(6))
        if (!$heard) { throw "No wake phrase recognized." }
        Publish-VoiceEvent "wake" $heard.Text
        return
    }

    $subDetect = Register-ObjectEvent -InputObject $recognizer -EventName SpeechDetected -SourceIdentifier "wake-detect"
    $subRec = Register-ObjectEvent -InputObject $recognizer -EventName SpeechRecognized -SourceIdentifier "wake-rec"
    $subRej = Register-ObjectEvent -InputObject $recognizer -EventName SpeechRecognitionRejected -SourceIdentifier "wake-rej"
    try {
        Publish-VoiceEvent "ready" "" @{ language = $recognizer.RecognizerInfo.Culture.Name; device = if ($devices.Count) { $devices[0] } else { "" } }
        $recognizer.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
        $deadline = [DateTime]::UtcNow.AddHours(2)
        $mode = "wake"
        $dictateUntil = [DateTime]::MinValue
        $peak = 0
        while ([DateTime]::UtcNow -lt $deadline) {
            if ($OwnerPid -and !(Get-Process -Id $OwnerPid -ErrorAction SilentlyContinue)) { break }
            $peak = [Math]::Max($peak, [int]$recognizer.AudioLevel)
            if ($mode -eq "dictate" -and [DateTime]::UtcNow -ge $dictateUntil) {
                $dictation.Enabled = $false
                $grammar.Enabled = $true
                $inlineGrammar.Enabled = $true
                $mode = "wake"
                Publish-VoiceEvent "miss" "No command heard after wake phrase." @{ detail = if ($peak -eq 0) { "no_signal" } else { "timeout" }; peak_level = $peak }
            }
            $ev = Wait-Event -Timeout 1
            if (-not $ev) { continue }
            $sid = $ev.SourceIdentifier
            $arg = $ev.SourceEventArgs
            Remove-Event -EventIdentifier $ev.EventIdentifier
            if ($sid -eq "wake-detect") { continue }
            if ($sid -eq "wake-rej") {
                if ($mode -eq "dictate") {
                    $dictation.Enabled = $false
                    $grammar.Enabled = $true
                    $inlineGrammar.Enabled = $true
                    $mode = "wake"
                    Publish-VoiceEvent "miss" "Command unclear after wake phrase." @{ detail = "low_confidence"; peak_level = $peak }
                }
                continue
            }
            if ($sid -ne "wake-rec" -or -not $arg.Result) { continue }
            $res = $arg.Result
            $gname = $res.Grammar.Name
            $text = $res.Text.Trim()
            if ($mode -eq "wake") {
                if ($gname -eq "wake") {
                    $minConf = if ($text -imatch '^(?:Jarvis|Demon)$') { 0.58 } else { 0.45 }
                    if ($res.Confidence -lt $minConf) { continue }
                    if ($text -match '(stop|pause)$') {
                        Publish-VoiceEvent "interrupt" ""
                        continue
                    }
                    Publish-VoiceEvent "wake" "" @{ confidence = [Math]::Round($res.Confidence, 3) }
                    $grammar.Enabled = $false
                    $inlineGrammar.Enabled = $false
                    $dictation.Enabled = $true
                    $mode = "dictate"
                    $peak = 0
                    $dictateUntil = [DateTime]::UtcNow.AddSeconds(9)
                } elseif ($gname -eq "inline" -and $res.Confidence -ge 0.42) {
                    $cmd = ($text -replace '^(?:Hey\s+)?(?:Demon|Jarvis)[\s,]*', '').Trim()
                    if ($cmd -match '^(stop|pause)$') {
                        Publish-VoiceEvent "interrupt" ""
                    } elseif ($cmd) {
                        Publish-VoiceEvent "wake" "" @{ confidence = [Math]::Round($res.Confidence, 3) }
                        Publish-VoiceEvent "transcript" $cmd @{ confidence = [Math]::Round($res.Confidence, 3); peak_level = $peak }
                    }
                }
            } elseif ($mode -eq "dictate" -and $gname -eq "dictation") {
                $dictation.Enabled = $false
                $grammar.Enabled = $true
                $inlineGrammar.Enabled = $true
                $mode = "wake"
                if ($res.Confidence -ge 0.30 -and $text) {
                    Publish-VoiceEvent "transcript" $text @{ confidence = [Math]::Round($res.Confidence, 3); peak_level = $peak }
                } else {
                    Publish-VoiceEvent "miss" "Command unclear after wake phrase." @{ detail = "low_confidence"; peak_level = $peak }
                }
            }
        }
        $recognizer.RecognizeAsyncCancel()
    } finally {
        foreach ($sid in @("wake-detect", "wake-rec", "wake-rej")) {
            Unregister-Event -SourceIdentifier $sid -ErrorAction SilentlyContinue
        }
        Get-Event | Remove-Event -ErrorAction SilentlyContinue
    }
} finally { $recognizer.Dispose() }
