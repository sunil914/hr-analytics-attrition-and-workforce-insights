#!/usr/bin/env python3
"""Validate and copy the committed employee-level Tableau source."""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE_COLUMNS = [
    "Age", "Attrition", "BusinessTravel", "DailyRate", "Department",
    "DistanceFromHome", "Education", "EducationField", "EmployeeCount",
    "EmployeeNumber", "EnvironmentSatisfaction", "Gender", "HourlyRate",
    "JobInvolvement", "JobLevel", "JobRole", "JobSatisfaction",
    "MaritalStatus", "MonthlyIncome", "MonthlyRate", "NumCompaniesWorked",
    "Over18", "OverTime", "PercentSalaryHike", "PerformanceRating",
    "RelationshipSatisfaction", "StandardHours", "StockOptionLevel",
    "TotalWorkingYears", "TrainingTimesLastYear", "WorkLifeBalance",
    "YearsAtCompany", "YearsInCurrentRole", "YearsSinceLastPromotion",
    "YearsWithCurrManager",
]
DERIVED_COLUMNS = ["Attrition Flag", "Age Band", "Tenure Band", "Income Band"]
EXPECTED_ROWS = 1_470
EXPECTED_ATTRITIONS = 237
EXPECTED_ATTRITION_RATE = 16.12
EXPECTED_SHA256 = "988ab632ae57bb334d70763035823f938e181d3724868dcd78da68b7da29f7a7"
EXPECTED_OVERTIME_RATES = {"Yes": 30.53, "No": 10.44}
SATISFACTION_FIELDS = (
    "EnvironmentSatisfaction",
    "JobInvolvement",
    "JobSatisfaction",
    "RelationshipSatisfaction",
    "WorkLifeBalance",
)
EXPECTED_FILTER_DOMAINS = {
    "BusinessTravel": {"Non-Travel", "Travel_Frequently", "Travel_Rarely"},
    "Department": {"Human Resources", "Research & Development", "Sales"},
    "EducationField": {
        "Human Resources", "Life Sciences", "Marketing", "Medical", "Other",
        "Technical Degree",
    },
    "Gender": {"Female", "Male"},
    "JobRole": {
        "Healthcare Representative", "Human Resources", "Laboratory Technician",
        "Manager", "Manufacturing Director", "Research Director",
        "Research Scientist", "Sales Executive", "Sales Representative",
    },
    "MaritalStatus": {"Divorced", "Married", "Single"},
}
EXPECTED_SOURCE_DOMAINS = {
    "EmployeeCount": {"1"},
    "Over18": {"Y"},
    "StandardHours": {"80"},
    "Education": {"1", "2", "3", "4", "5"},
    "JobLevel": {"1", "2", "3", "4", "5"},
    "PerformanceRating": {"3", "4"},
    "StockOptionLevel": {"0", "1", "2", "3"},
}
EXPECTED_NUMERIC_RANGES = {
    "Age": (18, 60),
    "MonthlyIncome": (1_009, 19_999),
    "YearsAtCompany": (0, 40),
    "TotalWorkingYears": (0, 40),
    "DailyRate": (102, 1_499),
    "DistanceFromHome": (1, 29),
    "HourlyRate": (30, 100),
    "MonthlyRate": (2_094, 26_999),
    "NumCompaniesWorked": (0, 9),
    "PercentSalaryHike": (11, 25),
    "TrainingTimesLastYear": (0, 6),
}
EXPECTED_SALARY_HIKE_RANGES = {
    3: (11, 19),
    4: (20, 25),
}



def age_band(age: int) -> str:
    if age < 25:
        return "Under 25"
    if age < 35:
        return "25-34"
    if age < 45:
        return "35-44"
    if age < 55:
        return "45-54"
    return "55+"


def tenure_band(years: int) -> str:
    if years <= 1:
        return "0-1"
    if years <= 4:
        return "2-4"
    if years <= 9:
        return "5-9"
    if years <= 19:
        return "10-19"
    return "20+"


def income_band(income: int) -> str:
    if income < 3_000:
        return "Under 3000"
    if income < 6_000:
        return "3000-5999"
    if income < 10_000:
        return "6000-9999"
    return "10000+"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate(path: Path) -> tuple[int, int, float, float, float, dict[str, float]]:
    rows = attritions = tenure_total = income_total = 0
    employee_numbers: set[int] = set()
    overtime = {"Yes": [0, 0], "No": [0, 0]}

    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        expected_columns = SOURCE_COLUMNS + DERIVED_COLUMNS
        if reader.fieldnames != expected_columns:
            raise ValueError(
                "Tableau source columns do not match the documented schema.\n"
                f"Expected: {expected_columns}\nReceived: {reader.fieldnames}"
            )

        for line_number, row in enumerate(reader, start=2):
            blank_fields = [
                field for field in expected_columns
                if not row[field].strip()
            ]
            if blank_fields:
                raise ValueError(
                    f"Blank source value on CSV line {line_number}: "
                    f"{', '.join(blank_fields)}."
                )

            try:
                employee_number = int(row["EmployeeNumber"])
                age = int(row["Age"])
                tenure = int(row["YearsAtCompany"])
                income = int(row["MonthlyIncome"])
                attrition_flag = int(row["Attrition Flag"])
                total_working_years = int(row["TotalWorkingYears"])
                role_years = int(row["YearsInCurrentRole"])
                promotion_years = int(row["YearsSinceLastPromotion"])
                manager_years = int(row["YearsWithCurrManager"])
                daily_rate = int(row["DailyRate"])
                distance_from_home = int(row["DistanceFromHome"])
                hourly_rate = int(row["HourlyRate"])
                monthly_rate = int(row["MonthlyRate"])
                companies_worked = int(row["NumCompaniesWorked"])
                salary_hike = int(row["PercentSalaryHike"])
                performance_rating = int(row["PerformanceRating"])
                training_times = int(row["TrainingTimesLastYear"])
                satisfaction = {
                    field: int(row[field]) for field in SATISFACTION_FIELDS
                }
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Invalid numeric value on CSV line {line_number}."
                ) from exc

            if employee_number in employee_numbers:
                raise ValueError(f"Duplicate EmployeeNumber: {employee_number}")
            employee_numbers.add(employee_number)

            if employee_number <= 0:
                raise ValueError(
                    f"EmployeeNumber must be positive on CSV line {line_number}."
                )
            numeric_values = {
                "Age": age,
                "MonthlyIncome": income,
                "YearsAtCompany": tenure,
                "TotalWorkingYears": total_working_years,
                "DailyRate": daily_rate,
                "DistanceFromHome": distance_from_home,
                "HourlyRate": hourly_rate,
                "MonthlyRate": monthly_rate,
                "NumCompaniesWorked": companies_worked,
                "PercentSalaryHike": salary_hike,
                "TrainingTimesLastYear": training_times,
            }
            for field, (minimum, maximum) in EXPECTED_NUMERIC_RANGES.items():
                value = numeric_values[field]
                if not minimum <= value <= maximum:
                    raise ValueError(
                        f"{field} must be between {minimum:,} and "
                        f"{maximum:,} on CSV line {line_number}."
                    )
            rating_hike_range = EXPECTED_SALARY_HIKE_RANGES.get(
                performance_rating
            )
            if rating_hike_range is None:
                raise ValueError(
                    f"Unexpected PerformanceRating on CSV line {line_number}: "
                    f"{performance_rating}."
                )
            minimum_hike, maximum_hike = rating_hike_range
            if not minimum_hike <= salary_hike <= maximum_hike:
                raise ValueError(
                    f"PercentSalaryHike must be between {minimum_hike} and "
                    f"{maximum_hike} for PerformanceRating "
                    f"{performance_rating} on CSV line {line_number}."
                )
            if tenure > total_working_years:
                raise ValueError(
                    f"Invalid company tenure on CSV line {line_number}."
                )
            timeline_fields = {
                "YearsInCurrentRole": role_years,
                "YearsSinceLastPromotion": promotion_years,
                "YearsWithCurrManager": manager_years,
            }
            for field, value in timeline_fields.items():
                if value < 0 or value > tenure:
                    raise ValueError(
                        f"{field} exceeds company tenure on CSV line {line_number}."
                    )
            for field, value in satisfaction.items():
                if value not in range(1, 5):
                    raise ValueError(
                        f"{field} must be between 1 and 4 on CSV line {line_number}."
                    )

            for field, expected_values in EXPECTED_FILTER_DOMAINS.items():
                if row[field] not in expected_values:
                    allowed = ", ".join(sorted(expected_values))
                    raise ValueError(
                        f"Unexpected {field} value on CSV line {line_number}: "
                        f"{row[field]!r}. Expected one of: {allowed}."
                    )

            for field, expected_values in EXPECTED_SOURCE_DOMAINS.items():
                if row[field] not in expected_values:
                    allowed = ", ".join(sorted(expected_values))
                    raise ValueError(
                        f"Unexpected {field} value on CSV line {line_number}: "
                        f"{row[field]!r}. Expected one of: {allowed}."
                    )

            expected_attrition = int(row["Attrition"] == "Yes")
            if row["Attrition"] not in {"Yes", "No"} or attrition_flag != expected_attrition:
                raise ValueError(f"Attrition Flag mismatch on CSV line {line_number}.")
            if row["Age Band"] != age_band(age):
                raise ValueError(f"Age Band mismatch on CSV line {line_number}.")
            if row["Tenure Band"] != tenure_band(tenure):
                raise ValueError(f"Tenure Band mismatch on CSV line {line_number}.")
            if row["Income Band"] != income_band(income):
                raise ValueError(f"Income Band mismatch on CSV line {line_number}.")

            over_time = row["OverTime"]
            if over_time not in overtime:
                raise ValueError(f"Unexpected OverTime value on CSV line {line_number}.")
            overtime[over_time][0] += 1
            overtime[over_time][1] += attrition_flag
            rows += 1
            attritions += attrition_flag
            tenure_total += tenure
            income_total += income

    if rows == 0:
        raise ValueError("Tableau source contains no employee rows.")
    attrition_rate = round(100 * attritions / rows, 2)
    average_tenure = round(tenure_total / rows, 2)
    average_income = round(income_total / rows, 2)
    overtime_rates = {
        value: round(100 * counts[1] / counts[0], 2)
        for value, counts in overtime.items()
    }
    checks = {
        "employees": (rows, EXPECTED_ROWS),
        "unique employee numbers": (len(employee_numbers), EXPECTED_ROWS),
        "attritions": (attritions, EXPECTED_ATTRITIONS),
        "attrition rate": (attrition_rate, EXPECTED_ATTRITION_RATE),
        "average tenure": (average_tenure, 7.01),
        "average monthly income": (average_income, 6_502.93),
        "overtime attrition rate": (overtime_rates["Yes"], EXPECTED_OVERTIME_RATES["Yes"]),
        "non-overtime attrition rate": (overtime_rates["No"], EXPECTED_OVERTIME_RATES["No"]),
    }
    failures = [
        f"{name}: expected {expected}, got {actual}"
        for name, (actual, expected) in checks.items()
        if actual != expected
    ]
    if failures:
        raise ValueError("Validation failed:\n- " + "\n- ".join(failures))
    return rows, attritions, attrition_rate, average_tenure, average_income, overtime_rates


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate and copy the employee-level Tableau source."
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT / "data" / "hr_attrition_clean.csv",
        help="committed clean CSV (default: data/hr_attrition_clean.csv)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "tableau" / "hr_attrition_tableau.csv",
        help="validated Tableau CSV (default: tableau/hr_attrition_tableau.csv)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate the employee source without creating or replacing the Tableau CSV.",
    )
    args = parser.parse_args()

    source = args.source.resolve()
    output = args.output.resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Tableau source not found: {source}")
    if not args.check_only and source == output:
        raise ValueError("Source and output paths must be different.")

    digest = sha256(source)
    if digest != EXPECTED_SHA256:
        raise ValueError(
            f"SHA-256 mismatch: expected {EXPECTED_SHA256}, got {digest}"
        )
    rows, attritions, attrition_rate, average_tenure, average_income, overtime_rates = validate(source)

    if args.check_only:
        print(
            f"Validation passed for {rows:,} employees; "
            "no Tableau output written."
        )
        print(f"Attritions: {attritions:,}")
        print(f"Attrition rate: {attrition_rate:.2f}%")
        print(f"Average tenure: {average_tenure:.2f} years")
        print(f"Average monthly income: ${average_income:,.2f}")
        print(f"Overtime attrition: {overtime_rates['Yes']:.2f}%")
        print(f"Non-overtime attrition: {overtime_rates['No']:.2f}%")
        print(f"SHA-256: {digest}")
        return

    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix="hr-tableau-", suffix=".csv", dir=output.parent
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(source, temporary)
        copied_digest = sha256(temporary)
        if copied_digest != EXPECTED_SHA256:
            raise ValueError(
                f"Copied SHA-256 mismatch: expected {EXPECTED_SHA256}, got {copied_digest}"
            )
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)

    print(f"Prepared {rows:,} Tableau employee rows in {output}.")
    print(f"Attritions: {attritions:,}")
    print(f"Attrition rate: {attrition_rate:.2f}%")
    print(f"Average tenure: {average_tenure:.2f} years")
    print(f"Average monthly income: ${average_income:,.2f}")
    print(f"Overtime attrition: {overtime_rates['Yes']:.2f}%")
    print(f"Non-overtime attrition: {overtime_rates['No']:.2f}%")
    print(f"SHA-256: {digest}")


if __name__ == "__main__":
    main()
