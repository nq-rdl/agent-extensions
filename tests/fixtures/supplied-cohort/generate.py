"""Regenerate the supplied-cohort SQL fixtures (#516) with released query-builder.

Run with query-builder v0.10.0 installed. CI does not run this file: the SQL it writes
is committed, so the tests read a fixed text. All names are synthetic.

    python tests/fixtures/supplied-cohort/generate.py
"""

from pathlib import Path

from clinical.query import CohortQuery
from pypika_queries import SensitivityLevel, SqlType
from pypika_queries.supplied import SuppliedCohort, SuppliedColumn, SuppliedKind

HERE = Path(__file__).resolve().parent

SAMPLE = SuppliedCohort(
    name="sample_cohort",
    file="sample_cohort.csv",
    table="SampleCohort",
    key=("study_id",),
    columns=(
        SuppliedColumn("study_id", SqlType.varchar(20), sensitivity=SensitivityLevel.PERSONAL),
        SuppliedColumn("participant_urn", SqlType.varchar(10), sensitivity=SensitivityLevel.HEALTH),
    ),
)

SAMPLE_CODES = SuppliedCohort(
    name="sample_codes",
    file="sample_codes.csv",
    table="SampleCodes",
    key=("code",),
    columns=(SuppliedColumn("code", SqlType.varchar(20), sensitivity=SensitivityLevel.PUBLIC),),
    kind=SuppliedKind.REFERENCE,
)


def cohort_sql() -> str:
    query = (
        CohortQuery.for_schema("omop")
        .from_supplied_cohort(SAMPLE, urn_column="participant_urn")
        .with_demographics()
    )
    return query.to_sql()


def reference_header() -> str:
    return SAMPLE_CODES.header_line()


if __name__ == "__main__":
    (HERE / "sample_cohort_request.sql").write_text(cohort_sql())
    (HERE / "sample_codes_header.txt").write_text(reference_header() + "\n")
    print("wrote", HERE / "sample_cohort_request.sql")
