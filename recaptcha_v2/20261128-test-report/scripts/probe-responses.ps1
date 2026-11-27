# reCAPTCHA v2 sample - inspect response bodies/headers (ASCII-only).
param(
  [string]$BaseUrl = 'https://mmh4753023.execute-api.us-east-1.amazonaws.com',
  [string]$BasicAuth = 'admin:admin',
  [string]$OutDir = 'd:\work\playwright\recaptcha_v2\artifacts'
)

$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($BasicAuth))
$headers = @{ Authorization = "Basic $b64" }
$loginUrl = "$BaseUrl/login"
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }

function Probe {
  param([string]$Name, [string]$Body, [string]$SaveAs)

  $req = [System.Net.HttpWebRequest]::Create($loginUrl)
  $req.Method = 'POST'
  $req.Headers.Add('Authorization', "Basic $b64")
  $req.ContentType = 'application/x-www-form-urlencoded'
  $bytes = [Text.Encoding]::UTF8.GetBytes($Body)
  $req.ContentLength = $bytes.Length
  $s = $req.GetRequestStream(); $s.Write($bytes, 0, $bytes.Length); $s.Close()

  $resp = $null
  try { $resp = $req.GetResponse() }
  catch [System.Net.WebException] { $resp = $_.Exception.Response }

  $code = [int]$resp.StatusCode
  $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
  $text = $reader.ReadToEnd(); $reader.Close()

  $title = if ($text -match '<title>(.*?)</title>') { $matches[1] } else { '' }
  $err = if ($text -match 'class="error"[^>]*>\s*([^<]*)') { $matches[1].Trim() } else { '(none)' }
  $userVal = if ($text -match 'name="username"[^>]*value="([^"]*)"') { $matches[1] } else { '(none)' }
  $hdr = @{}
  foreach ($k in $resp.Headers.AllKeys) {
    if ($k -match 'Retry|RateLimit|X-Amzn-Trace') { $hdr[$k] = $resp.Headers[$k] }
  }
  if ($SaveAs) { [IO.File]::WriteAllText((Join-Path $OutDir $SaveAs), $text, [Text.Encoding]::UTF8) }

  [pscustomobject]@{
    test = $Name; status = $code; error = $err; userEcho = $userVal; len = $text.Length
    headers = (($hdr.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join ' | ')
    saved = $SaveAs
  }
}

Probe -Name 'no token (after limit?)' -Body 'username=admin&password=admin' -SaveAs 'no-token.html'
Probe -Name 'bogus token'             -Body 'username=admin&password=admin&g-recaptcha-response=INVALID_TOKEN_123' -SaveAs 'bogus-token.html'
