$ErrorActionPreference = "Stop"

$cppRoot = $PSScriptRoot
$repoRoot = Split-Path -Parent $cppRoot
$testDir = Join-Path $cppRoot "build\tests\Debug"
$serverExe = Join-Path $cppRoot "build\server\Debug\secureexam_server.exe"
$resultsLog = Join-Path $cppRoot "review_test_results.txt"

function Write-Result([string] $message) {
    Add-Content -Path $resultsLog -Value $message -Encoding utf8
    Write-Output $message
}

function Read-Exact([System.Net.Sockets.NetworkStream] $stream, [int] $count) {
    $buffer = New-Object byte[] $count
    $offset = 0
    while ($offset -lt $count) {
        $read = $stream.Read($buffer, $offset, $count - $offset)
        if ($read -le 0) { throw "Server closed the connection before the full frame arrived." }
        $offset += $read
    }
    return ,$buffer
}

function Send-Frame([System.Net.Sockets.NetworkStream] $stream, [byte] $type, [byte] $flags, [byte[]] $payload) {
    $header = [byte[]]@(0x45, 0x58, $type, $flags, 0, 0, 0, 0)
    $lengthBytes = [BitConverter]::GetBytes([uint32]$payload.Length)
    [Array]::Reverse($lengthBytes)
    [Array]::Copy($lengthBytes, 0, $header, 4, 4)
    $stream.Write($header, 0, $header.Length)
    if ($payload.Length -gt 0) { $stream.Write($payload, 0, $payload.Length) }
    return $header.Length + $payload.Length
}

function Read-Frame([System.Net.Sockets.NetworkStream] $stream) {
    $header = Read-Exact $stream 8
    if ($header[0] -ne 0x45 -or $header[1] -ne 0x58) { throw "Received a frame with invalid EX magic bytes." }
    $lengthBytes = [byte[]]@($header[4], $header[5], $header[6], $header[7])
    [Array]::Reverse($lengthBytes)
    $length = [BitConverter]::ToUInt32($lengthBytes, 0)
    if ($length -gt 16MB) { throw "Server frame exceeds the protocol's 16 MB limit." }
    $payload = if ($length -gt 0) { Read-Exact $stream ([int]$length) } else { [byte[]]@() }
    return [pscustomobject]@{
        Type = [byte]$header[2]
        Flags = [byte]$header[3]
        Payload = [byte[]]$payload
        WireBytes = 8 + [int]$length
    }
}

function Get-MiBPerSecond([int] $bytes, [double] $seconds) {
    if ($seconds -le 0) { return "n/a" }
    return [Math]::Round(($bytes / 1MB) / $seconds, 3)
}

Set-Content -Path $resultsLog -Value "SecureExam-LAN Review Test Results" -Encoding utf8
Write-Result "Run time: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
Write-Result ""

foreach ($test in @(
    @{ Name = "CodecRoundtrip"; Executable = "test_codec.exe" },
    @{ Name = "StateMachine"; Executable = "test_state.exe" },
    @{ Name = "CryptoTamper"; Executable = "test_crypto.exe" }
)) {
    $path = Join-Path $testDir $test.Executable
    if (-not (Test-Path $path)) {
        throw "Missing $path. Build the C++ project first (see commands in the project README)."
    }
    $output = & $path 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Result "$($test.Name): FAILED (exit $LASTEXITCODE)"
        foreach ($line in $output) { Write-Result ([string]$line) }
        throw "$($test.Name) failed."
    }
    Write-Result "$($test.Name): PASSED"
    foreach ($line in $output) { Write-Result ([string]$line) }
}

if (-not (Test-Path $serverExe)) {
    throw "Missing server executable: $serverExe. Build the C++ project first."
}

$portProbe = [System.Net.Sockets.TcpClient]::new()
try {
    $portProbe.Connect("127.0.0.1", 8080)
    throw "TCP port 8080 is already in use. Stop the existing service before running the handshake test."
}
catch [System.Net.Sockets.SocketException] {
    # Connection refused means the fixed demo port is available.
}
finally {
    $portProbe.Dispose()
}

$serverStdout = Join-Path $cppRoot "review_server_stdout.tmp"
$serverStderr = Join-Path $cppRoot "review_server_stderr.tmp"
$serverProcess = $null
$client = $null
$testRuntimeRoot = $null
try {
    # Use an isolated temporary teacher-data tree so no real student records or
    # submissions are read or changed by the integration/performance check.
    $testRuntimeRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("SecureExamReview-" + [Guid]::NewGuid().ToString("N"))
    if (Test-Path $testRuntimeRoot) { throw "Temporary test directory unexpectedly already exists." }
    $testPaperDir = Join-Path $testRuntimeRoot "teacher-data\papers"
    New-Item -ItemType Directory -Path $testPaperDir -Force | Out-Null
    $samplePdf = Get-ChildItem (Join-Path $repoRoot "teacher-data\papers") -Filter "*.pdf" -File | Select-Object -First 1
    if (-not $samplePdf) { throw "No existing sample PDF is available for the download timing check." }
    $testStudentId = "REVIEWTEST"
    $testPassword = "review-only-test-password"
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $passwordHash = ([BitConverter]::ToString($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($testPassword)))).Replace("-", "").ToLowerInvariant()
    }
    finally { $sha.Dispose() }
    $testStudentsJson = ConvertTo-Json -InputObject @(@{ student_id = $testStudentId; password_sha256 = $passwordHash }) -Depth 3
    [System.IO.File]::WriteAllText(
        (Join-Path $testRuntimeRoot "teacher-data\students.json"),
        $testStudentsJson,
        [System.Text.UTF8Encoding]::new($false)
    )
    Copy-Item -LiteralPath $samplePdf.FullName -Destination (Join-Path $testPaperDir "$testStudentId.pdf")
    Write-Result "Isolated test account and sample paper prepared in a temporary directory."

    $serverProcess = Start-Process -FilePath $serverExe -WorkingDirectory $testRuntimeRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $serverStdout -RedirectStandardError $serverStderr

    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 200
        if ($serverProcess.HasExited) { throw "C++ server exited during startup. See $serverStderr" }
        $readyProbe = [System.Net.Sockets.TcpClient]::new()
        try {
            $readyProbe.Connect("127.0.0.1", 8080)
            $ready = $true
            break
        }
        catch [System.Net.Sockets.SocketException] {
            # Wait for server startup and retry.
        }
        finally {
            $readyProbe.Dispose()
        }
    }
    if (-not $ready) { throw "C++ server did not begin listening on TCP 8080 within 6 seconds." }

    $client = [System.Net.Sockets.TcpClient]::new()
    $client.ReceiveTimeout = 5000
    $client.SendTimeout = 5000
    $connectTimer = [System.Diagnostics.Stopwatch]::StartNew()
    $client.Connect("127.0.0.1", 8080)
    $connectTimer.Stop()
    $stream = $client.GetStream()

    $payload = [System.Text.Encoding]::UTF8.GetBytes('{"client":"review-test"}')
    $handshakeTimer = [System.Diagnostics.Stopwatch]::StartNew()
    [void](Send-Frame $stream 1 0 $payload)
    $helloReply = Read-Frame $stream
    $handshakeTimer.Stop()
    if ($helloReply.Type -ne 1 -or $helloReply.Flags -ne 0) {
        throw "Server reply was not a valid EX HELLO frame."
    }
    $replyText = [System.Text.Encoding]::UTF8.GetString($helloReply.Payload)
    $replyJson = $replyText | ConvertFrom-Json
    if ($replyJson.protocol -ne "SecureExam-LAN" -or $replyJson.version -ne 1) {
        throw "Unexpected server HELLO payload: $replyText"
    }
    Write-Result "Client-server EX HELLO handshake (TCP 8080): PASSED"
    Write-Result "Server reply: $replyText"
    Write-Result ("TCP connect time: {0:N3} ms" -f $connectTimer.Elapsed.TotalMilliseconds)
    Write-Result ("EX HELLO round-trip time: {0:N3} ms" -f $handshakeTimer.Elapsed.TotalMilliseconds)

    # Authenticate using only the temporary test account and receive its assigned PDF.
    $authPayload = [System.Text.Encoding]::UTF8.GetBytes((@{
        student_id = $testStudentId
        password_sha256 = $passwordHash
    } | ConvertTo-Json -Compress))
    $downloadTimer = [System.Diagnostics.Stopwatch]::StartNew()
    [void](Send-Frame $stream 2 0 $authPayload)
    $authReply = Read-Frame $stream
    if ($authReply.Type -ne 2) { throw "Expected AUTH response before paper download." }
    $authResult = [System.Text.Encoding]::UTF8.GetString($authReply.Payload) | ConvertFrom-Json
    if (-not $authResult.accepted) { throw "Temporary test account authentication failed: $($authResult.message)" }
    $paperFrame = Read-Frame $stream
    $downloadTimer.Stop()
    if ($paperFrame.Type -ne 3 -or $paperFrame.Flags -ne 1 -or $paperFrame.Payload.Length -lt 28) {
        throw "Expected an encrypted PAPER frame with an IV and authentication tag."
    }
    $downloadMbps = Get-MiBPerSecond $paperFrame.WireBytes $downloadTimer.Elapsed.TotalSeconds
    Write-Result ("Paper download: {0} encrypted payload bytes ({1} wire bytes including EX header) in {2:N3} ms; {3} MiB/s. Timing includes authentication and server-side AES-GCM encryption." -f ($paperFrame.Payload.Length - 28), $paperFrame.WireBytes, $downloadTimer.Elapsed.TotalMilliseconds, $downloadMbps)

    # Acknowledge the exact encrypted payload so the server advances to READY.
    $hashProvider = [System.Security.Cryptography.SHA256]::Create()
    try {
        $paperHash = ([BitConverter]::ToString($hashProvider.ComputeHash($paperFrame.Payload))).Replace("-", "").ToLowerInvariant()
    }
    finally { $hashProvider.Dispose() }
    $ackPayload = [System.Text.Encoding]::UTF8.GetBytes((@{
        student_id = $testStudentId
        paper_hash = $paperHash
    } | ConvertTo-Json -Compress))
    [void](Send-Frame $stream 4 0 $ackPayload)
    $keyReply = Read-Frame $stream
    $readyReply = Read-Frame $stream
    if ($keyReply.Type -ne 6 -or $readyReply.Type -ne 5) { throw "Server did not complete PAPER_ACK / KEY_RELEASE / READY sequence." }

    # Measure the project's SUBMIT message (JSON answers) through its server ACK.
    $syntheticAnswer = "A" * 65536
    $submitPayload = [System.Text.Encoding]::UTF8.GetBytes((@{
        student_id = $testStudentId
        answers_json = (@{ review_test = $syntheticAnswer } | ConvertTo-Json -Compress)
    } | ConvertTo-Json -Compress))
    $uploadTimer = [System.Diagnostics.Stopwatch]::StartNew()
    $submitWireBytes = Send-Frame $stream 7 0 $submitPayload
    $submitAck = Read-Frame $stream
    $uploadTimer.Stop()
    if ($submitAck.Type -ne 8) { throw "Expected SUBMIT_ACK after sending the review test submission." }
    $uploadMbps = Get-MiBPerSecond $submitWireBytes $uploadTimer.Elapsed.TotalSeconds
    Write-Result ("Synthetic answer submission upload: {0} payload bytes ({1} wire bytes including EX header) to SUBMIT_ACK in {2:N3} ms; {3} MiB/s. Payload contains a 64 KiB test answer; timing includes server acknowledgment." -f $submitPayload.Length, $submitWireBytes, $uploadTimer.Elapsed.TotalMilliseconds, $uploadMbps)
}
catch {
    Write-Result "Client-server EX HELLO handshake (TCP 8080): FAILED"
    Write-Result $_.Exception.Message
    throw
}
finally {
    if ($client) { $client.Dispose() }
    if ($serverProcess -and -not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -Force -ErrorAction SilentlyContinue
        $serverProcess.WaitForExit()
    }
    if (Test-Path $serverStdout) { Get-Content $serverStdout | ForEach-Object { Write-Result ([string]$_) } }
    if (Test-Path $serverStderr) { Get-Content $serverStderr | ForEach-Object { Write-Result ([string]$_) } }
    Remove-Item $serverStdout, $serverStderr -Force -ErrorAction SilentlyContinue
    if ($testRuntimeRoot -and (Test-Path $testRuntimeRoot)) {
        $resolvedTemp = [System.IO.Path]::GetFullPath($testRuntimeRoot)
        $expectedPrefix = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
        if ($resolvedTemp.StartsWith($expectedPrefix, [System.StringComparison]::OrdinalIgnoreCase) -and
            (Split-Path -Leaf $resolvedTemp) -match '^SecureExamReview-[0-9a-f]{32}$') {
            Remove-Item -LiteralPath $resolvedTemp -Recurse -Force
        }
    }
}

Write-Result ""
Write-Result "Evidence log saved to: $resultsLog"
