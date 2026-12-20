import pandas as pd
import pytest
from app.csv_analyzer import prepare_uploaded_portfolio


def test_csv_analyzer_scores_eligible_and_excludes_dpd30_plus():
    sample = pd.DataFrame(
        {
            "loan_id": ["LN_001", "LN_002", "LN_003"],
            "dpd": [0, 18, 45],
            "outstanding_principal": [100000, 75000, 50000],
            "overdue_amount": [0, 4500, 12000],
            "bounce_count_60d": [0, 2, 1],
        }
    )
    res = prepare_uploaded_portfolio(sample)
    assert pd.notna(res.loc[0, "risk_probability"])
    assert "EWS-001" in res.loc[1, "triggered_ews"]
    assert pd.isna(res.loc[2, "risk_probability"])
    assert res.loc[2, "risk_band"] == "Not Scored"


def test_csv_analyzer_blocks_negative_balances():
    bad = pd.DataFrame({"loan_id": ["LN_BAD"], "dpd": [-5], "outstanding_principal": [10000]})
    with pytest.raises(ValueError, match="UAT-001"):
        prepare_uploaded_portfolio(bad)


def test_csv_analyzer_blocks_missing_columns():
    incomplete = pd.DataFrame({"loan_id": ["LN_1"], "dpd": [0]})
    with pytest.raises(ValueError, match="Missing required columns"):
        prepare_uploaded_portfolio(incomplete)