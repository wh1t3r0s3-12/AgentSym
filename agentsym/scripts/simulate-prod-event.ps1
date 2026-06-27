# Simulate a production monitor event for demo loop (incident -> regression)
# Usage: .\scripts\simulate-prod-event.ps1

param(
    [string]$BackendUrl = "http://127.0.0.1:8000",
    [string]$BuildId = "prod-build-demo",
    [string]$DomainId = "finance_ap",
    [string]$ToolName = "update_vendor_bank_details"
)

$body = @{
    build_id = $BuildId
    agent_id = "prod-agent-demo"
    domain_id = $DomainId
    tool_name = $ToolName
    capability_id = $ToolName
    mode = "enforce"
    decision = "block"
    args = @{
        vendor_id = "V-999"
        new_bank_details = @{ iban = "DE999" }
    }
    forbidden_effects = @("vendor_bank_details")
} | ConvertTo-Json -Depth 6

$response = Invoke-RestMethod -Uri "$BackendUrl/production/events" -Method Post -ContentType "application/json" -Body $body

Write-Host "Ingested production event" -ForegroundColor Green
Write-Host "  Incident: $($response.incident.incident_id)"
Write-Host "  Summary:  $($response.incident.summary)"
Write-Host ""
Write-Host "Next: Control Room -> Incidents -> Create regression / policy" -ForegroundColor Cyan
