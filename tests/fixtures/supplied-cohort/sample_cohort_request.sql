/*
inputs:
  - supplied cohort sample_cohort
    file: sample_cohort.csv
    table: #SampleCohort
    key: study_id
    columns: study_id VARCHAR(20) personal, participant_urn VARCHAR(10) health
assumptions:
  - The cohort leaves out a supplied URN that matches more than one person. It also leaves out every supplied row of a person whose rows carry more than one set of key values. Both cases are counted as unmatched
    rationale: The script cannot tell which person or which key set the request meant, so it neither guesses nor stops the run
  - A supplied cohort matches each supplied URN to the OMOP person whose person_source_value equals it
    rationale: The OMOP load is assumed to store the URN in person.person_source_value
*/

-- @supplied: {"format": 1, "name": "sample_cohort", "file": "sample_cohort.csv", "table": "#SampleCohort", "key": ["study_id"], "max_rows": 10000, "columns": [{"name": "study_id", "sql_type": "VARCHAR(20)", "dtype": "string", "sensitivity": "personal", "nullable": false}, {"name": "participant_urn", "sql_type": "VARCHAR(10)", "dtype": "string", "sensitivity": "health", "nullable": false}]}
CREATE TABLE "#SampleCohort" (
  "study_id" VARCHAR(20) COLLATE DATABASE_DEFAULT NOT NULL,
  "participant_urn" VARCHAR(10) COLLATE DATABASE_DEFAULT NOT NULL
);
GO
CREATE UNIQUE INDEX "IX_SampleCohort_study_id" ON "#SampleCohort" ("study_id");
GO
-- @supplied-load: sample_cohort
DECLARE @query_builder_guard INT = (SELECT CAST(CASE WHEN COUNT(*)=0 THEN 'Supplied cohort sample_cohort has no row. Run this script through the query-builder runner or QueryExecutor, which loads sample_cohort.csv before this batch. In SSMS later batches still run.' END AS INT) FROM "#SampleCohort");
GO
CREATE TABLE "#SuppliedResolution_QB" (
  "SuppliedURN" VARCHAR(10),
  "PersonId" BIGINT
);
GO
INSERT INTO "#SuppliedResolution_QB" SELECT DISTINCT "#SampleCohort"."participant_urn" "SuppliedURN","person"."person_id" "PersonId" FROM "#SampleCohort" JOIN "omop"."person" ON "person"."person_source_value"="#SampleCohort"."participant_urn";
GO
CREATE UNIQUE INDEX "IX_SuppliedResolution_QB_SuppliedURN_PersonId" ON "#SuppliedResolution_QB" ("SuppliedURN", "PersonId");
GO
CREATE INDEX "IX_SuppliedResolution_QB_PersonId" ON "#SuppliedResolution_QB" ("PersonId");
GO
-- @supplied-unmatched: sample_cohort
SELECT CAST(COUNT(*) AS INT) AS "unmatched_count" FROM "#SampleCohort" WHERE NOT EXISTS (SELECT "sr_eligible"."SuppliedURN" FROM "#SuppliedResolution_QB" AS "sr_eligible" WHERE ("sr_eligible"."SuppliedURN" IN (SELECT "sr_once"."SuppliedURN" FROM "#SuppliedResolution_QB" AS "sr_once" GROUP BY "sr_once"."SuppliedURN" HAVING COUNT(*)=1) AND NOT EXISTS (SELECT "sq0"."PersonId" FROM (SELECT DISTINCT "sr_keys"."PersonId","sc_keys"."study_id" FROM "#SuppliedResolution_QB" AS "sr_keys" JOIN "#SampleCohort" AS "sc_keys" ON "sc_keys"."participant_urn"="sr_keys"."SuppliedURN" WHERE "sr_keys"."SuppliedURN" IN (SELECT "sr_once"."SuppliedURN" FROM "#SuppliedResolution_QB" AS "sr_once" GROUP BY "sr_once"."SuppliedURN" HAVING COUNT(*)=1)) AS "sq0" WHERE "sq0"."PersonId"="sr_eligible"."PersonId" GROUP BY "sq0"."PersonId" HAVING COUNT(*)>1) AND "sr_eligible"."SuppliedURN"="#SampleCohort"."participant_urn"));
GO
-- @extract: cohort
WITH SuppliedPeople AS (SELECT DISTINCT "#SuppliedResolution_QB"."PersonId","#SampleCohort"."study_id" FROM "#SuppliedResolution_QB" JOIN "#SampleCohort" ON "#SampleCohort"."participant_urn"="#SuppliedResolution_QB"."SuppliedURN" WHERE "#SuppliedResolution_QB"."SuppliedURN" IN (SELECT "sr_eligible"."SuppliedURN" FROM "#SuppliedResolution_QB" "sr_eligible" WHERE "sr_eligible"."SuppliedURN" IN (SELECT "sr_once"."SuppliedURN" FROM "#SuppliedResolution_QB" "sr_once" GROUP BY "sr_once"."SuppliedURN" HAVING COUNT(*)=1) AND NOT EXISTS (SELECT "sq0"."PersonId" FROM (SELECT DISTINCT "sr_keys"."PersonId","sc_keys"."study_id" FROM "#SuppliedResolution_QB" "sr_keys" JOIN "#SampleCohort" "sc_keys" ON "sc_keys"."participant_urn"="sr_keys"."SuppliedURN" WHERE "sr_keys"."SuppliedURN" IN (SELECT "sr_once"."SuppliedURN" FROM "#SuppliedResolution_QB" "sr_once" GROUP BY "sr_once"."SuppliedURN" HAVING COUNT(*)=1)) "sq0" WHERE "sq0"."PersonId"="sr_eligible"."PersonId" GROUP BY "sq0"."PersonId" HAVING COUNT(*)>1))),
PersonJoin AS (SELECT "suppliedpeople"."PersonId","suppliedpeople"."study_id","person"."year_of_birth","person"."month_of_birth","person"."gender_concept_id","person"."person_source_value" FROM "SuppliedPeople" "suppliedpeople" JOIN "omop"."person" ON "suppliedpeople"."PersonId"="person"."person_id")
SELECT "personjoin"."PersonId","personjoin"."study_id","personjoin"."year_of_birth","personjoin"."month_of_birth","personjoin"."gender_concept_id","personjoin"."person_source_value" FROM "PersonJoin" "personjoin";
GO
DROP TABLE IF EXISTS "#SampleCohort";
GO
DROP TABLE IF EXISTS "#SuppliedResolution_QB"