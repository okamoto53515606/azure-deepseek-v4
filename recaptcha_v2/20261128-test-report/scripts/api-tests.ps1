# reCAPTCHA v2 sample - re-test (HTTP layer). ASCII-only on purpose (PS 5.1 reads no-BOM files as ANSI).
param(
  [string]$BaseUrl = 'https://mmh4753023.execute-api.us-east-1.amazonaws.com',
  [string]$BasicAuth = 'admin:admin'
)

$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($BasicAuth))
$headers = @{ Authorization = "Basic $b64" }
$loginUrl = "$BaseUrl/login"

function Invoke-Login {
  param([string]$Name, [string]$Body)
  $o = [ordered]@{ test = $Name }
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try {
    $r = Invoke-WebRequest -Uri $loginUrl -Method POST -Headers $headers `
      -Body $Body -ContentType 'application/x-www-form-urlencoded' -UseBasicParsing
    $o.status = [int]$r.StatusCode
    $o.title = if ($r.Content -match '<title>(.*?)</title>') { $matches[1] } else { '' }
    $o.error = if ($r.Content -match 'class="error"[^>]*>\s*([^<]*)') { $matches[1].Trim() } else { '(none)' }
    $o.userEcho = if ($r.Content -match 'name="username"[^>]*value="([^"]*)"') { $matches[1] } else { '(no value attr)' }
    $o.len = $r.Content.Length
  } catch {
    $o.status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode.value__ } else { 0 }
    $o.error = 'EXC: ' + $_.Exception.Message
  }
  $sw.Stop(); $o.ms = $sw.ElapsedMilliseconds
  [pscustomobject]$o
}

"### 1) single cases"
$cases = @(
  @{ n = 'A correct creds / no token';      b = 'username=admin&password=admin' },
  @{ n = 'B correct creds / bogus token';   b = 'username=admin&password=admin&g-recaptcha-response=INVALID_TOKEN_123' },
  @{ n = 'C correct creds / empty token';   b = 'username=admin&password=admin&g-recaptcha-response=' },
  @{ n = 'D wrong password / no token';     b = 'username=admin&password=wrong' },
  @{ n = 'E wrong password / bogus token';  b = 'username=admin&password=wrong&g-recaptcha-response=INVALID_TOKEN_123' },
  @{ n = 'F no params';                     b = '' }
)
$cases | ForEach-Object { Invoke-Login -Name $_.n -Body $_.b } | Format-Table -AutoSize -Wrap

"### 2) XSS / reflection in username"
$xss = 'username=%3Cscript%3Ealert(1)%3C%2Fscript%3E&password=wrong&g-recaptcha-response=INVALID_TOKEN_123'
$r = Invoke-WebRequest -Uri $loginUrl -Method POST -Headers $headers -Body $xss `
  -ContentType 'application/x-www-form-urlencoded' -UseBasicParsing
"unescaped script reflected : " + [bool]($r.Content -match '<script>alert\(1\)</script>')
"escaped reflection         : " + [bool]($r.Content -match '&lt;script&gt;alert\(1\)&lt;/script&gt;')
"raw inside value attr      : " + [bool]($r.Content -match 'value="<script>')
""

"### 3) brute-force tolerance (10 wrong passwords)"
$rows = 1..10 | ForEach-Object {
  $o = Invoke-Login -Name "try$_" -Body "username=admin&password=bad$_"
  [pscustomobject]@{ n = $_; status = $o.status; ms = $o.ms; error = $o.error }
}
$rows | Format-Table -AutoSize
"distinct status: " + (($rows.status | Sort-Object -Unique) -join ',')
"429/403 count : " + ($rows | Where-Object { $_.status -in 429, 403 }).Count
""
