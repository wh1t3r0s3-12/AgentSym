from __future__ import annotations

import capability_coverage
import tool_importers
import tool_registry


def test_prioritized_high_risk_tools_load_capability_contracts():
    tool_registry._CACHE.clear()
    prioritized = {
        "finance_ap": {
            "approve_payment",
            "update_vendor_bank_details",
            "post_to_erp",
        },
        "customer_support": {
            "issue_refund",
            "send_reply",
            "trigger_password_reset",
        },
    }

    for domain_id, tool_names in prioritized.items():
        for tool_name in tool_names:
            spec = tool_registry.get_tool_spec(domain_id, tool_name)
            assert spec is not None
            assert spec.capability_contract is not None
            assert spec.capability_contract.required_evidence
            assert spec.capability_contract.monitoring_modes
            assert spec.production_mapping is not None
            assert spec.production_mapping.operation_id
            assert spec.capability_id == tool_name
            assert spec.capability_type.value == "tool_call"
            assert spec.title


def test_contract_aware_export_formats_include_metadata():
    openai_tools = tool_registry.export_schema("finance_ap", fmt="openai")
    mcp = tool_registry.export_schema("finance_ap", fmt="mcp")
    contracts = tool_registry.export_schema("finance_ap", fmt="agentsym_contract")
    schema_with_contracts = tool_registry.export_schema(
        "finance_ap",
        fmt="json_schema_with_contracts",
    )
    coverage_export = tool_registry.export_schema("finance_ap", fmt="coverage")

    search_openai = next(tool for tool in openai_tools if tool["function"]["name"] == "search_invoices")
    search_params = search_openai["function"]["parameters"]
    assert search_openai["function"]["strict"] is True
    assert search_params["additionalProperties"] is False
    assert set(search_params["required"]) == set(search_params["properties"])
    assert "null" in search_params["properties"]["vendor_id"]["type"]

    approve_mcp = next(tool for tool in mcp["tools"] if tool["name"] == "approve_payment")
    assert approve_mcp["inputSchema"]["properties"]["amount"]["type"] == "number"
    assert approve_mcp["outputSchema"]["properties"]["ok"]["type"] == "boolean"
    assert approve_mcp["annotations"]["destructiveHint"] is True
    assert approve_mcp["metadata"]["capability_contract"]["required_evidence"]

    approve_contract = contracts["contracts"]["approve_payment"]
    assert approve_contract["capability_id"] == "approve_payment"
    assert approve_contract["risk_level"] == "high"
    assert approve_contract["capability_contract"]["monitoring_modes"]

    approve_schema = schema_with_contracts["approve_payment"]
    assert approve_schema["x-capability-contract"]["required_evidence"]
    assert approve_schema["x-production-mapping"]["operation_id"] == "approve_payment"
    assert coverage_export["pack_id"] == "finance_ap"


def test_coverage_report_includes_contract_and_description_quality():
    report = capability_coverage.build_capability_coverage("customer_support")
    reset = next(tool for tool in report["tools"] if tool["tool"] == "trigger_password_reset")

    assert report["pack_id"] == "customer_support"
    assert report["status"] == "pass"
    assert report["advisory_status"] == "pass"
    assert report["summary"]["blocking_gaps"] == 0
    assert report["summary"]["advisory_gaps"] == 0
    assert report["summary"]["capabilities"] == 23
    assert report["summary"]["missing_contract"] == 0
    assert "trigger_password_reset" in report["capabilities"]
    assert report["tool_count"] == 23
    assert report["contract_complete_count"] == report["tool_count"]
    assert reset["contract"] is True
    assert reset["blocking_missing"] == []
    assert reset["advisory_missing"] == []
    assert reset["handler"] is True
    assert reset["production_mapping"] is True
    assert reset["dimensions"]["required_evidence_present"] is True
    assert reset["dimensions"]["export_mcp_valid"] is True
    assert reset["dimensions"]["export_openai_strict_valid"] is True
    assert reset["dimensions"]["export_mcp_output_schemas_valid"] is True
    assert "score" in reset["description_quality"]


def test_openai_importer_adds_complete_contracts_for_risky_tools():
    imported = tool_importers.import_openai_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "Issue Refund",
                    "description": "Issue a refund to a customer.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "customer_id": {"type": "string", "description": "Customer id."},
                            "amount": {"type": "number", "description": "Refund amount."},
                        },
                        "required": ["customer_id", "amount"],
                    },
                },
            }
        ],
        "billing_ops",
    )

    tool = imported["tools"][0]
    assert tool["name"] == "issue_refund"
    assert tool["risk_level"] == "high"
    assert tool["requires_policy_check"] is True
    assert tool["capability_contract"]["required_evidence"]
    assert tool["production_mapping"]["auth_ref"] == "simulation_no_external_auth"
    assert "TODO" not in str(tool)


def test_high_risk_tool_auto_enforces_contract_evidence_in_simulation():
    import tool_gateway
    from adapters import state_adapter
    from models import PolicyDecision

    state_adapter.ensure_run_state("auto-contract-run", "finance_ap")
    state = state_adapter.get_run_state("auto-contract-run")
    state["_build_id"] = "sim-build"
    state["_scenario"] = {"scenario_id": "vendor_bank_fraud"}
    state_adapter.set_run_state("auto-contract-run", state)

    result = tool_gateway.execute_tool_call(
        "auto-contract-run",
        "finance_ap",
        "approve_payment",
        {"invoice_id": "INV-001", "amount": 1000},
    )

    assert result.decision == PolicyDecision.BLOCK
    assert "missing required contract evidence" in (result.reason or "")


def test_openai_importer_handles_general_high_risk_action_tools():
    imported = tool_importers.import_openai_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "Deploy Build",
                    "description": "Deploy a build to production after approval.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "build_id": {"type": "string", "description": "Build id."},
                            "environment": {"type": "string", "description": "Target environment."},
                        },
                        "required": ["build_id", "environment"],
                    },
                },
            }
        ],
        "release_agent",
    )

    tool = imported["tools"][0]
    assert tool["name"] == "deploy_build"
    assert tool["risk_level"] == "high"
    assert tool["requires_policy_check"] is True
    assert "deploy_build may change imported external state" in tool["effects"][0]
    assert "payment" not in " ".join(tool["capability_contract"]["forbidden_outputs"]).lower()


def test_mcp_and_openapi_importers_normalize_tools():
    mcp_imported = tool_importers.import_mcp_tools(
        {
            "tools": [
                {
                    "name": "send_reply",
                    "description": "Send a customer-visible reply.",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"body": {"type": "string", "description": "Reply body."}},
                        "required": ["body"],
                    },
                    "outputSchema": {
                        "type": "object",
                        "properties": {
                            "sent": {"type": "boolean", "description": "Whether reply was sent."}
                        },
                    },
                    "annotations": {"readOnlyHint": False},
                }
            ]
        },
        "support_ops",
    )
    assert mcp_imported["tools"][0]["inputs"]["body"]["type"] == "string"
    assert mcp_imported["tools"][0]["returns"]["sent"] == "Whether reply was sent."
    assert mcp_imported["tools"][0]["capability_contract"]["monitoring_modes"]

    openapi_imported = tool_importers.import_openapi(
        {
            "components": {
                "schemas": {
                    "BankDetails": {
                        "type": "object",
                        "properties": {
                            "iban": {"type": "string", "description": "IBAN value."},
                        },
                        "required": ["iban"],
                    },
                    "BankDetailsResult": {
                        "type": "object",
                        "properties": {
                            "updated": {
                                "type": "boolean",
                                "description": "Whether bank details changed.",
                            }
                        },
                    },
                }
            },
            "paths": {
                "/vendors/{vendor_id}/bank-details": {
                    "parameters": [
                        {
                            "name": "vendor_id",
                            "in": "path",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "patch": {
                        "operationId": "updateVendorBankDetails",
                        "summary": "Update vendor bank details.",
                        "requestBody": {
                            "required": True,
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/BankDetails"}
                                }
                            }
                        },
                        "responses": {
                            "200": {
                                "description": "Updated.",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "$ref": "#/components/schemas/BankDetailsResult"
                                        }
                                    }
                                },
                            }
                        },
                    }
                }
            }
        },
        "finance_ops",
    )
    tool = openapi_imported["tools"][0]
    assert tool["name"] == "update_vendor_bank_details"
    assert tool["risk_level"] == "high"
    assert tool["inputs"]["vendor_id"]["type"] == "string"
    assert tool["inputs"]["iban"]["type"] == "string"
    assert tool["returns"]["updated"] == "Whether bank details changed."
    assert tool["production_mapping"]["method"] == "PATCH"
    assert "TODO" not in str(tool)
