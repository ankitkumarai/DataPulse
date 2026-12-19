"""End-to-end comparative questions, denominators, missing data and ambiguity."""

import pandas as pd
import pytest

from backend.tests.test_ask import ask, upload
from backend.tests.test_ask import client as ask_client

client = ask_client


def customers():
    return pd.DataFrame(
        {
            "Age": [20, 30, 40, 50, 60, 70, 80, 20],
            "Gender": ["Male", "Male", "Female", "Male", "Female", "Male", "Female", "Male"],
            "Review": ["Good", "Good", "Average", "Poor", "Poor", "Average", "Good", "Poor"],
            "Education": ["School", "UG", "UG", "PG", "PG", "PG", "School", "UG"],
            "Purchased": ["Yes", "Yes", "No", "Yes", "No", "Yes", "No", "No"],
        }
    )


@pytest.mark.parametrize(
    "question,mode",
    [
        ("Which gender has a higher average age?", "group_mean"),
        ("What is the purchase rate among School-educated customers?", "rate"),
        ("Which review categories have the same number of purchases?", "tied_counts"),
        ("Among customers older than 60, how many purchased the product?", "cohort_count"),
        ("Among male customers, what percentage purchased?", "rate"),
        (
            "What is the difference between the average age of purchasers and non-purchasers?",
            "mean_difference",
        ),
        ("What percentage of Average-review customers purchased?", "rate"),
        ("Are women more likely to purchase than men?", "group_rate"),
        ("Which education background seems least likely to buy?", "group_rate"),
        ("Give me a breakdown of customers by gender and whether they purchased.", "breakdown"),
    ],
)
def test_requested_patterns(client, question, mode):
    uid = upload(client, "csv", customers(), filename="costumer.csv")
    result = ask(client, uid, question)
    assert result.status == "success", result
    assert result.intent.mode == mode
    if mode == "rate":
        expected = (4, 5) if "male" in question else (1, 2)
        assert result.values["count"] == expected[0]
        assert result.values["denominator"] == expected[1]
        assert result.values["percentage"] == pytest.approx(expected[0] / expected[1] * 100)
    elif mode == "cohort_count":
        assert result.values["count"] == 1
    elif mode == "group_mean":
        assert result.table.rows[0][0] == "Female"
        assert result.table.rows[0][1] == 60
    elif mode == "tied_counts":
        assert set(result.table.rows) == {("Average", 1), ("Poor", 1)}
    elif mode == "mean_difference":
        assert result.values["first_average"] == 42.5
        assert result.values["second_average"] == 50
        assert result.values["difference"] == -7.5
    elif mode == "breakdown":
        assert set(result.table.rows) == {("Male", 4, 1, 5), ("Female", 0, 3, 3)}
    elif mode == "group_rate" and "women" in question:
        assert result.summary.startswith("No.")
        assert result.values["difference_percentage_points"] == -80
    elif mode == "group_rate":
        assert result.table.rows[0][0] == "UG"


def test_missing_outcomes_and_empty_cohort(client):
    data = customers()
    data.loc[0, "Purchased"] = None
    uid = upload(client, "csv", data, filename="customers.csv")
    result = ask(client, uid, "What is the purchase rate among School-educated customers?")
    assert result.values["denominator"] == 1
    assert result.values["percentage"] == 0
    assert any("Missing" in warning for warning in result.warnings)
    empty = ask(client, uid, "Among customers older than 100, what percentage purchased?")
    assert empty.values["percentage"] is None
    assert empty.values["denominator"] == 0


def test_renamed_dataset_and_extra_qualifiers(client):
    data = customers().rename(columns={"Age": "Salary", "Gender": "Team", "Purchased": "Active"})
    data["Team"] = data["Team"].replace({"Male": "Engineering", "Female": "Sales"})
    uid = upload(client, "csv", data, filename="employees.csv")
    result = ask(client, uid, "What is the active rate among Engineering employees?")
    assert result.values["percentage"] == 80
    result = ask(client, uid, "Which team has a higher average salary?")
    assert result.status == "success"
    assert result.table.rows[0][0] == "Sales"
    rejected = ask(client, uid, "What is the active rate among Engineering employees in Atlantis?")
    assert rejected.status != "success"


def test_ties_and_unknown_outcomes(client):
    data = customers()
    data["Purchased"] = ["Yes", "No", "Yes", "No", "Yes", "No", "Yes", "No"]
    uid = upload(client, "csv", data, filename="customers.csv")
    tied = ask(client, uid, "Which education background seems most likely to buy?")
    assert tied.status == "success"
    assert tied.table.rows[0][0] == "School"
    # Two groups with identical rates must both be mentioned, never an arbitrary winner.
    data["Education"] = ["A", "A", "B", "B", "A", "A", "B", "B"]
    uid = upload(client, "csv", data, filename="customers.csv")
    tied = ask(client, uid, "Which education group is least likely to purchase?")
    assert "A, B" in tied.summary
    data.loc[0, "Purchased"] = None
    uid = upload(client, "csv", data, filename="customers.csv")
    breakdown = ask(
        client, uid, "Give me a breakdown of customers by gender and whether they purchased."
    )
    assert "unknown_outcome" in breakdown.table.columns
    assert sum(row[-1] for row in breakdown.table.rows) == len(data)


def test_ambiguous_values_and_unsupported_trailing_filters(client):
    data = customers()
    data["OtherEducation"] = data["Education"]
    uid = upload(client, "csv", data, filename="customers.csv")
    result = ask(client, uid, "What is the purchase rate among School customers?")
    assert result.status == "clarification"
    explicit = ask(client, uid, "What is the purchase rate among School-educated customers?")
    assert explicit.status == "success"
    extra = ask(client, uid, "Are women more likely to purchase than men over 60?")
    assert extra.status != "success"


def test_numeric_filter_boundaries_and_multiple_conditions(client):
    data = customers()
    uid = upload(client, "csv", data, filename="customers.csv")
    strict = ask(client, uid, "Among customers older than 70, how many purchased?")
    assert strict.values["count"] == 0
    inclusive = ask(client, uid, "Among Age at least 70 customers, how many purchased?")
    assert inclusive.values["count"] == 1
    multiple = ask(
        client, uid, "Among male customers with PG education, what percentage purchased?"
    )
    assert multiple.values["count"] == 2
    assert multiple.values["denominator"] == 2


@pytest.mark.parametrize("outcome,expected", [("Yes", 100), ("No", 0)])
def test_uniform_outcomes(client, outcome, expected):
    data = customers()
    data["Purchased"] = outcome
    uid = upload(client, "csv", data, filename="customers.csv")
    result = ask(client, uid, "What is the purchase rate among School-educated customers?")
    assert result.status == "success", result
    assert result.values["percentage"] == expected
    assert result.values["denominator"] == 2


def test_generic_percentage_wording(client):
    data = customers().rename(columns={"Gender": "Team", "Purchased": "Active"})
    data["Team"] = data["Team"].replace({"Male": "Engineering", "Female": "Sales"})
    uid = upload(client, "csv", data, filename="employees.csv")
    result = ask(client, uid, "What percentage of Engineering employees active?")
    assert result.values["percentage"] == 80
