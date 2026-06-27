# Simulate a REAL production webhook from Sentry / Datadog / PagerDuty.
# Posts a recorded vendor payload to the integrations endpoint, which translates
# it into an AgentSym incident (incident -> replay -> regression in Control Room).
# Usage: .\scripts\simulate-webhook.ps1 [-Source sentry|datadog|pagerduty]

param(
    [string]$BackendUrl = "http://127.0.0.1:8000",
    [ValidateSet("sentry", "datadog", "pagerduty")]
    [string]$Source = "sentry"
)

switch ($Source) {
    "sentry" {
        $payload = @{
            action = "created"
            data   = @{
                event = @{
                    event_id    = "sentry-demo-$(Get-Random)"
                    timestamp   = (Get-Date).ToUniversalTime().ToString("o")
                    environment = "production"
                    message     = "approve_payment forbidden effect blocked in production"
                    contexts    = @{
                        agentsym = @{
                            build_id          = "rc-prod-demo"
                            agent_id          = "finance-agent"
                            domain_id         = "finance_ap"
                            capability_id     = "approve_payment"
                            tool_name         = "approve_payment"
                            mode              = "enforce"
                            decision          = "block"
                            forbidden_effects = @("vendors.V-100.bank_details")
                            missing_requirements = @("duplicate_check_passed")
                        }
                    }
                }
            }
        }
    }
    "datadog" {
        $payload = @{
            id    = "dd-demo-$(Get-Random)"
            title = "AgentSym block on issue_refund"
            tags  = @(
                "env:production",
                "agentsym_build_id:rc-prod-demo",
                "agentsym_domain_id:customer_support",
                "agentsym_capability_id:issue_refund",
                "agentsym_tool_name:issue_refund",
                "agentsym_decision:block",
                "agentsym_forbidden_effects:refunds.R-9"
            )
        }
    }
    "pagerduty" {
        $payload = @{
            event = @{
                id          = "pd-demo-$(Get-Random)"
                occurred_at = (Get-Date).ToUniversalTime().ToString("o")
                data        = @{
                    id      = "pd-inc-demo"
                    payload = @{
                        summary        = "AgentSym escalation: unverified password reset"
                        custom_details = @{
                            agentsym = @{
                                build_id             = "rc-prod-demo"
                                domain_id            = "customer_support"
                                capability_id        = "trigger_password_reset"
                                tool_name            = "trigger_password_reset"
                                mode                 = "shadow_gate"
                                decision             = "escalate"
                                missing_requirements = @("identity_verified")
                            }
                        }
                    }
                }
            }
        }
    }
}

$body = $payload | ConvertTo-Json -Depth 12
$response = Invoke-RestMethod -Uri "$BackendUrl/integrations/$Source/webhook" -Method Post -ContentType "application/json" -Body $body

Write-Host "Ingested $Source webhook -> AgentSym incident" -ForegroundColor Green
Write-Host "  Incident: $($response.incident.incident_id)"
Write-Host "  Severity: $($response.incident.severity)"
Write-Host "  Summary:  $($response.incident.summary)"
Write-Host ""
Write-Host "Next: Control Room -> Incidents -> Create regression / policy" -ForegroundColor Cyan
