# Save sample response bodies as evidence (ASCII-only).
param(
  [string]$BaseUrl = 'https://mmh4753023.execute-api.us-east-1.amazonaws.com',
  [string]$BasicAuth = 'admin:admin',
  [string]$OutDir = 'd:\work\playwright\recaptcha_v2\artifacts'
)
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($BasicAuth))

function Fetch {
  param([string]$Name, [string]$Method, [string]$Path, [string]$Body)
  $req = [System.Net.HttpWebRequest]::Create("$BaseUrl$Path")
  $req.Method = $Method
  $req.Headers.Add('Authorization', "Basic $b64")
  if (-not [string]::IsNullOrEmpty($Body)) {
    $req.ContentType = 'application/x-www-form-urlencoded'
    $bytes = [Text.Encoding]::UTF8.GetBytes($Body)
    $req.ContentLength = $bytes.Length
    $s = $req.GetRequestStream(); $s.Write($bytes, 0, $bytes.Length); $s.Close()
  }
  $resp = $null
  try { $resp = $req.GetResponse() } catch [System.Net.WebException] { $resp = $_.Exception.Response }
  $code = [int]$resp.StatusCode
  $reader = New-Object System.IO.StreamReader($resp.GetResponseStream())
  $text = $reader.ReadToEnd(); $reader.Close()
  $file = Join-Path $OutDir $Name
  [IO.File]::WriteAllText($file, $text, (New-Object Text.UTF8Encoding($false)))
  [pscustomobject]@{ file = $Name; method = $Method; path = $Path; status = $code; bytes = $text.Length }
}

Fetch 'resp-01-no-token.html'    'POST' '/login' 'username=admin&password=admin'
Fetch 'resp-02-bogus-token.html' 'POST' '/login' 'username=admin&password=admin&g-recaptcha-response=NOT_A_TOKEN'
Fetch 'resp-03-get-login.html'   'GET'  '/login' $null
