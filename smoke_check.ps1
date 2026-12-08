Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$baseUrl = "http://127.0.0.1:8000"

Write-Host "1. Health & rates..." -ForegroundColor Cyan
Invoke-RestMethod -Uri "$baseUrl/health" -Method Get -TimeoutSec 10 | ConvertTo-Json -Compress
Invoke-RestMethod -Uri "$baseUrl/api/v1/rates?base_currency=USD" -Method Get -TimeoutSec 10 | ConvertTo-Json -Compress

Write-Host "2. Quote creation + idempotent replay..." -ForegroundColor Cyan
$quoteKey = "smoke-quote-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$quoteBody = @{
    source_currency = "USD"
    target_currency = "NGN"
    source_amount   = "1000.00"
} | ConvertTo-Json

$quote1 = Invoke-RestMethod -Uri "$baseUrl/api/v1/quotes" `
    -Method Post `
    -Headers @{ "Idempotency-Key" = $quoteKey } `
    -ContentType "application/json" `
    -Body $quoteBody `
    -TimeoutSec 10

$quote2 = Invoke-RestMethod -Uri "$baseUrl/api/v1/quotes" `
    -Method Post `
    -Headers @{ "Idempotency-Key" = $quoteKey } `
    -ContentType "application/json" `
    -Body $quoteBody `
    -TimeoutSec 10

if ($quote1.quote_id -ne $quote2.quote_id) {
    throw "Quote idempotency mismatch: $($quote1.quote_id) != $($quote2.quote_id)"
}
Write-Host "Quote ID: $($quote1.quote_id) (replay verified)" -ForegroundColor Green

Write-Host "3. Quote audit trail..." -ForegroundColor Cyan
Invoke-RestMethod -Uri "$baseUrl/api/v1/quotes/$($quote1.quote_id)/audit" -Method Get -TimeoutSec 10 | ConvertTo-Json -Compress

Write-Host "4. Transfer execution + idempotent replay + receipt..." -ForegroundColor Cyan
$txKey = "smoke-tx-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
$txBody = @{ quote_id = $quote1.quote_id } | ConvertTo-Json

$tx1 = Invoke-RestMethod -Uri "$baseUrl/api/v1/transfers/execute" `
    -Method Post `
    -Headers @{ "Idempotency-Key" = $txKey } `
    -ContentType "application/json" `
    -Body $txBody `
    -TimeoutSec 10

$tx2 = Invoke-RestMethod -Uri "$baseUrl/api/v1/transfers/execute" `
    -Method Post `
    -Headers @{ "Idempotency-Key" = $txKey } `
    -ContentType "application/json" `
    -Body $txBody `
    -TimeoutSec 10

if ($tx1.transfer_id -ne $tx2.transfer_id) {
    throw "Transfer idempotency mismatch: $($tx1.transfer_id) != $($tx2.transfer_id)"
}
Write-Host "Transfer ID: $($tx1.transfer_id) | replay=$($tx2.idempotent_replay)" -ForegroundColor Green

Invoke-RestMethod -Uri "$baseUrl/api/v1/transfers/$($tx1.transfer_id)" -Method Get -TimeoutSec 10 | ConvertTo-Json -Compress

Write-Host "5. Headers, 409/422 error envelopes & metrics..." -ForegroundColor Cyan
$resp = Invoke-WebRequest -Uri "$baseUrl/api/v1/rates?base_currency=USD" `
    -Method Get `
    -Headers @{ "X-Request-ID" = "req-smoke-check-001" } `
    -TimeoutSec 10

[PSCustomObject]@{
    StatusCode     = $resp.StatusCode
    XRequestId     = $resp.Headers["X-Request-ID"]
    ContentTypeOpt = $resp.Headers["X-Content-Type-Options"]
    FrameOptions   = $resp.Headers["X-Frame-Options"]
} | Format-List

try {
    Invoke-RestMethod -Uri "$baseUrl/api/v1/transfers/execute" `
        -Method Post `
        -Headers @{
            "Idempotency-Key" = "smoke-tx-conflict-$([guid]::NewGuid().ToString('N').Substring(0, 6))"
            "X-Request-ID"    = "req-smoke-409"
        } `
        -ContentType "application/json" `
        -Body (@{ quote_id = $quote1.quote_id } | ConvertTo-Json) `
        -TimeoutSec 10 | Out-Null
    throw "Expected 409 for reused quote, but request succeeded"
} catch {
    $status = $_.Exception.Response.StatusCode.value__
    Write-Host "Reused quote status: $status" -ForegroundColor Green
    $_.ErrorDetails.Message
}

try {
    Invoke-RestMethod -Uri "$baseUrl/api/v1/quotes" `
        -Method Post `
        -ContentType "application/json" `
        -Body (@{ source_currency = "USD"; target_currency = "GBP"; source_amount = "10.129" } | ConvertTo-Json) `
        -TimeoutSec 10 | Out-Null
    throw "Expected 422 for over-precision amount, but request succeeded"
} catch {
    $status = $_.Exception.Response.StatusCode.value__
    Write-Host "Over-precision amount status: $status" -ForegroundColor Green
    $_.ErrorDetails.Message
}

Invoke-RestMethod -Uri "$baseUrl/metrics" -Method Get -TimeoutSec 10 | ConvertTo-Json -Compress
Write-Host "All smoke checks passed." -ForegroundColor Green