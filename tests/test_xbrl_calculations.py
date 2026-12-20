import json
import os
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.ingestion import edgar_client


@pytest.fixture
def company_data(monkeypatch, tmp_path, temp_sqlite_db):
    annual = "0000001234-24-000010"
    q3 = "0000001234-24-000009"
    q2 = "0000001234-24-000008"
    prior_q2 = "0000001234-23-000008"

    filings = {
        annual: ("10-K", "2024-06-29", "2024-08-05"),
        q3: ("10-Q", "2024-03-30", "2024-05-03"),
        q2: ("10-Q", "2023-12-30", "2024-02-02"),
        prior_q2: ("10-Q", "2022-12-31", "2023-02-03"),
    }

    def fact(accession, start, end, value, fy, fp):
        form, _, filed = filings[accession]
        return {"accn": accession, "start": start, "end": end, "val": value, "fy": fy, "fp": fp, "form": form, "filed": filed}

    revenue = [
        fact(annual, "2023-07-02", "2024-06-29", 1200, 2024, "FY"),
        fact(q3, "2023-07-02", "2024-03-30", 800, 2024, "Q3"),
        fact(q3, "2023-12-31", "2024-03-30", 300, 2024, "Q3"),
        fact(q2, "2023-07-02", "2023-12-30", 500, 2024, "Q2"),
        fact(q2, "2023-10-01", "2023-12-30", 250, 2024, "Q2"),
        fact(q2, "2022-10-02", "2022-12-31", 175, 2024, "Q2"),
        fact(prior_q2, "2022-10-02", "2022-12-31", 200, 2023, "Q2"),
    ]
    company = {"facts": {"us-gaap": {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": revenue}},
        "OperatingIncomeLoss": {"units": {
            "USD": [
                fact(annual, "2023-07-02", "2024-06-29", 300, 2024, "FY"),
                fact(q2, "2023-07-02", "2023-12-30", 80, 2024, "Q2"),
                fact(q2, "2023-10-01", "2023-12-30", 50, 2024, "Q2"),
            ],
            "USD/shares": [fact(q2, "2023-10-01", "2023-12-30", 999, 2024, "Q2")],
        }},
    }}}
    recent_keys = ("accessionNumber", "form", "reportDate", "filingDate", "primaryDocument")
    recent_rows = [(accession, *fields, "report.htm") for accession, fields in filings.items()]
    submissions = {"filings": {"recent": dict(zip(recent_keys, zip(*recent_rows), strict=True))}}
    requests = []

    def sec_request(url):
        requests.append(url)
        data = company if "/companyfacts/" in url else submissions
        return SimpleNamespace(json=lambda **kwargs: deepcopy(data), content=json.dumps(data).encode())

    cache = Path("//?/" + tmp_path.as_posix()) if os.name == "nt" else tmp_path
    monkeypatch.setattr(edgar_client, "RAW_CACHE_DIR", cache)
    monkeypatch.setattr(edgar_client, "get_cik_for_ticker", lambda ticker: "0000001234")
    monkeypatch.setattr(edgar_client, "_sec_request", sec_request)
    return company, requests


def calculate(client, **overrides):
    return client.post("/api/v1/financials/calculate", json={
        "ticker": "TEST", "fiscal_year": 2024, "calculation": "operating_margin", **overrides,
    })


def test_fiscal_q2_margin_uses_discrete_reported_facts_and_cites_them(company_data):
    with TestClient(app) as client:
        response = calculate(client, fiscal_quarter=2)
        assert response.status_code == 200
        result = response.json()
        assert result["value"] == "20.00"
        assert result["unit"] == "%"
        numerator, denominator = result["inputs"]
        assert [item["value"] for item in result["inputs"]] == ["50", "250"]
        assert numerator["period"] == {"fiscal_year": 2024, "fiscal_quarter": 2, "start": "2023-10-01", "end": "2023-12-30"}
        numerator_fact, = numerator["facts"]
        denominator_fact, = denominator["facts"]
        assert numerator_fact["concept"] == "OperatingIncomeLoss"
        assert numerator_fact["unit"] == "USD"
        assert numerator_fact["accession_number"] == denominator_fact["accession_number"] == "0000001234-24-000008"
        assert numerator_fact["filing_url"].endswith("/000000123424000008/report.htm")
        assert numerator_fact["facts_url"].endswith("/us-gaap/OperatingIncomeLoss.json")
        annual = calculate(client).json()
        assert annual["value"] == "25.00"
    _, requests = company_data
    assert sum("/companyfacts/" in url for url in requests) == 1


def test_growth_matches_fiscal_quarters_across_calendar_years(company_data):
    with TestClient(app) as client:
        response = calculate(client, calculation="revenue_growth", fiscal_quarter=2)
        assert response.status_code == 200
        result = response.json()
        assert result["value"] == "25.00"
        current, prior = result["inputs"]
        assert current["period"]["fiscal_year"] == 2024
        assert prior["period"] == {"fiscal_year": 2023, "fiscal_quarter": 2, "start": "2022-10-02", "end": "2022-12-31"}
        assert prior["facts"][0]["accession_number"] == "0000001234-23-000008"


def test_q4_can_use_annual_less_q3_ytd_and_cites_both_facts(company_data):
    with TestClient(app) as client:
        result = calculate(client, calculation="revenue_growth", fiscal_quarter=4, comparison="qoq").json()
    assert result["value"] == "33.33"
    current, prior = result["inputs"]
    assert current["period"] == {"fiscal_year": 2024, "fiscal_quarter": 4, "start": "2024-03-31", "end": "2024-06-29"}
    assert current["value"] == "400"
    assert [fact["value"] for fact in current["facts"]] == ["1200", "800"]
    assert prior["value"] == "300"


def test_growth_rejects_incompatible_units(company_data):
    company, _ = company_data
    units = company["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]
    units["EUR"] = [units["USD"].pop()]
    with TestClient(app) as client:
        response = calculate(client, calculation="revenue_growth", fiscal_quarter=2)
    assert response.status_code == 422
    assert "unit" in response.json()["detail"].lower()


def test_margin_rejects_amounts_with_different_start_dates(company_data):
    company, _ = company_data
    company["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"][-1]["start"] = "2023-10-02"
    with TestClient(app) as client:
        response = calculate(client, fiscal_quarter=2)
    assert response.status_code == 422
    assert "period" in response.json()["detail"].lower()


def test_growth_rejects_zero_denominator(company_data):
    company, _ = company_data
    company["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"][-1]["val"] = 0
    with TestClient(app) as client:
        response = calculate(client, calculation="revenue_growth", fiscal_quarter=2)
    assert response.status_code == 422
    assert "denominator is zero" in response.json()["detail"]


def test_rejects_qoq_for_a_full_year(company_data):
    with TestClient(app) as client:
        response = calculate(client, calculation="revenue_growth", comparison="qoq")
    assert response.status_code == 422
    assert "requires a fiscal quarter" in response.json()["detail"]
