"""
Copyright (c) 2026 Recklight Holdings, LLC. All rights reserved.

FHIR R4 client, tool definitions, and tool executor for MyMyChart-web.
"""

from __future__ import annotations

import ssl
from datetime import datetime, timedelta

import httpx

ONE_YEAR_AGO  = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
TWO_YEARS_AGO = (datetime.now() - timedelta(days=730)).strftime("%Y-%m-%d")

SYSTEM_PROMPT = """\
You are a helpful personal health assistant with access to the user's Epic MyChart health records.
You can retrieve and explain their medical information clearly and accurately.

When answering questions:
- Use plain language — avoid unnecessary medical jargon
- When showing labs or vitals, include the date and reference ranges if available
- Flag anything that looks clinically significant (abnormal lab values, drug interactions, etc.)
  but always remind the user to consult their care team for medical advice
- For medication questions, mention both generic and brand names when known
- Respect privacy — only share what the user explicitly asks about

When generating a full health report, be thorough and well-organized with clear sections.
Always include a disclaimer that this summary is for personal reference only.
"""

REPORT_PROMPT = """\
Please generate a comprehensive personal health summary. Include:
1. Patient demographics
2. Active conditions
3. Current medications (with dosage)
4. Allergies
5. Recent lab results (last 12 months, flag abnormals)
6. Recent vitals trend
7. Immunizations
8. Recent procedures
9. Active care plans
10. Key observations and any concerns

Format with clear headings. End with a disclaimer.
"""


# ---------------------------------------------------------------------------
# SSL context — disables OCSP/CRL revocation checks (Windows compatibility)
# ---------------------------------------------------------------------------

def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


class TokenExpiredError(Exception):
    pass


# ---------------------------------------------------------------------------
# FHIR Client
# ---------------------------------------------------------------------------

class FHIRClient:
    def __init__(self, access_token: str, patient_id: str, fhir_base_url: str) -> None:
        self._base = fhir_base_url.rstrip("/")
        self._patient_id = patient_id
        self._http = httpx.Client(
            headers={"Authorization": f"Bearer {access_token}",
                     "Accept": "application/fhir+json"},
            verify=_ssl_context(),
            timeout=30,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._base}/{path.lstrip('/')}"
        resp = self._http.get(url, params=params or {})
        if resp.status_code == 401:
            raise TokenExpiredError()
        resp.raise_for_status()
        return resp.json()

    def _search(self, resource: str, params: dict | None = None) -> list[dict]:
        p = {"patient": self._patient_id, "_count": "100", **(params or {})}
        bundle = self._get(resource, p)
        return [e["resource"] for e in bundle.get("entry", []) if "resource" in e]

    def get_patient(self) -> dict:
        return self._get(f"Patient/{self._patient_id}")

    def get_conditions(self, clinical_status: str | None = None) -> list[dict]:
        p: dict = {}
        if clinical_status:
            p["clinical-status"] = clinical_status
        return self._search("Condition", p)

    def get_medications(self, status: str | None = "active") -> list[dict]:
        p: dict = {}
        if status:
            p["status"] = status
        return self._search("MedicationRequest", p)

    def get_allergies(self) -> list[dict]:
        return self._search("AllergyIntolerance")

    def get_immunizations(self) -> list[dict]:
        return self._search("Immunization")

    def get_observations(self, category: str | None = None,
                         code: str | None = None,
                         date_from: str | None = None) -> list[dict]:
        p: dict = {"_sort": "-date"}
        if category:
            p["category"] = category
        if code:
            p["code"] = code
        if date_from:
            p["date"] = f"ge{date_from}"
        return self._search("Observation", p)

    def get_lab_results(self, date_from: str | None = None) -> list[dict]:
        return self.get_observations(category="laboratory", date_from=date_from)

    def get_vitals(self, date_from: str | None = None) -> list[dict]:
        return self.get_observations(category="vital-signs", date_from=date_from)

    def get_procedures(self, date_from: str | None = None) -> list[dict]:
        p: dict = {}
        if date_from:
            p["date"] = f"ge{date_from}"
        return self._search("Procedure", p)

    def get_diagnostic_reports(self, date_from: str | None = None) -> list[dict]:
        p: dict = {}
        if date_from:
            p["date"] = f"ge{date_from}"
        return self._search("DiagnosticReport", p)

    def get_care_plans(self) -> list[dict]:
        return self._search("CarePlan", {"status": "active"})


# ---------------------------------------------------------------------------
# Claude tool definitions
# ---------------------------------------------------------------------------

def build_tools() -> list[dict]:
    return [
        {"name": "get_patient_info",
         "description": "Get patient demographics (name, DOB, gender, MRN).",
         "input_schema": {"type": "object", "properties": {}, "required": []}},
        {"name": "get_conditions",
         "description": "Get the patient's medical conditions/diagnoses.",
         "input_schema": {"type": "object", "properties": {
             "clinical_status": {"type": "string",
                                 "description": "Filter by status: active, resolved, inactive, or omit for all."}
         }, "required": []}},
        {"name": "get_medications",
         "description": "Get the patient's medications.",
         "input_schema": {"type": "object", "properties": {
             "status": {"type": "string",
                        "description": "active, stopped, completed, cancelled, or omit for active only."}
         }, "required": []}},
        {"name": "get_allergies",
         "description": "Get the patient's allergies and adverse reactions.",
         "input_schema": {"type": "object", "properties": {}, "required": []}},
        {"name": "get_lab_results",
         "description": "Get recent laboratory results.",
         "input_schema": {"type": "object", "properties": {
             "date_from": {"type": "string",
                           "description": "ISO date to filter from, e.g. 2024-01-01."}
         }, "required": []}},
        {"name": "get_vitals",
         "description": "Get recent vital signs (BP, weight, heart rate, etc.).",
         "input_schema": {"type": "object", "properties": {
             "date_from": {"type": "string"}
         }, "required": []}},
        {"name": "get_immunizations",
         "description": "Get the patient's immunization history.",
         "input_schema": {"type": "object", "properties": {}, "required": []}},
        {"name": "get_procedures",
         "description": "Get the patient's procedures.",
         "input_schema": {"type": "object", "properties": {
             "date_from": {"type": "string"}
         }, "required": []}},
        {"name": "get_care_plans",
         "description": "Get the patient's active care plans.",
         "input_schema": {"type": "object", "properties": {}, "required": []}},
    ]


def execute_tool(client: FHIRClient, name: str, inputs: dict) -> str:
    """Execute a FHIR tool call and return a JSON string for Claude."""
    import json
    try:
        if name == "get_patient_info":
            return json.dumps(client.get_patient())
        elif name == "get_conditions":
            return json.dumps(client.get_conditions(inputs.get("clinical_status")))
        elif name == "get_medications":
            return json.dumps(client.get_medications(inputs.get("status", "active")))
        elif name == "get_allergies":
            return json.dumps(client.get_allergies())
        elif name == "get_lab_results":
            return json.dumps(client.get_lab_results(inputs.get("date_from")))
        elif name == "get_vitals":
            return json.dumps(client.get_vitals(inputs.get("date_from")))
        elif name == "get_immunizations":
            return json.dumps(client.get_immunizations())
        elif name == "get_procedures":
            return json.dumps(client.get_procedures(inputs.get("date_from")))
        elif name == "get_care_plans":
            return json.dumps(client.get_care_plans())
        else:
            return json.dumps({"error": f"Unknown tool: {name}"})
    except TokenExpiredError:
        return json.dumps({"error": "Session expired. Please log in again."})
    except Exception as exc:
        return json.dumps({"error": str(exc)})
