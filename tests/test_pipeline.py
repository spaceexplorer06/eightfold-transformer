import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.normalize import normalize_phone, normalize_date, normalize_country, normalize_skill
from core.models import RawRecord
from core.merge import merge_records
from core.project import project, DEFAULT_CONFIG, ProjectionError
from core.validate import validate_output
from core.detect import detect_source
from core.pipeline import run_pipeline


class TestNormalize(unittest.TestCase):
    def test_phone_10_digit_defaults_india(self):
        self.assertEqual(normalize_phone("9876543210"), "+919876543210")

    def test_phone_already_has_country_code(self):
        self.assertEqual(normalize_phone("+1 415 555 0199"), "+14155550199")

    def test_phone_garbage_returns_none(self):
        self.assertIsNone(normalize_phone(""))
        self.assertIsNone(normalize_phone(None))

    def test_date_month_year_text(self):
        self.assertEqual(normalize_date("Jan 2020"), "2020-01")
        self.assertEqual(normalize_date("January 2020"), "2020-01")

    def test_date_iso(self):
        self.assertEqual(normalize_date("2020-06"), "2020-06")
        self.assertEqual(normalize_date("2020-06-15"), "2020-06")

    def test_date_present(self):
        self.assertEqual(normalize_date("present"), "present")

    def test_date_unparseable_returns_none(self):
        self.assertIsNone(normalize_date("sometime last year"))

    def test_country_alias(self):
        self.assertEqual(normalize_country("India"), "IN")
        self.assertEqual(normalize_country("usa"), "US")

    def test_country_already_code(self):
        self.assertEqual(normalize_country("gb"), "GB")

    def test_country_unknown_returns_none(self):
        self.assertIsNone(normalize_country("Narnia"))

    def test_skill_alias_canonicalized(self):
        self.assertEqual(normalize_skill("js"), "JavaScript")
        self.assertEqual(normalize_skill("k8s"), "Kubernetes")

    def test_skill_unknown_passthrough(self):
        self.assertEqual(normalize_skill("Bayesian Optimization"), "Bayesian Optimization")


class TestMerge(unittest.TestCase):
    def test_merges_two_sources_by_email(self):
        records = [
            RawRecord("csv", "a.csv", {"email": "a@x.com"}, {"full_name": "A Test", "emails": ["a@x.com"]}, {"full_name": 0.9, "emails": 0.9}),
            RawRecord("ats_json", "b.json", {"email": "a@x.com"}, {"headline": "Engineer"}, {"headline": 0.8}),
        ]
        profiles = merge_records(records)
        self.assertEqual(len(profiles), 1)
        self.assertEqual(profiles[0].full_name, "A Test")
        self.assertEqual(profiles[0].headline, "Engineer")

    def test_keeps_separate_candidates_with_no_shared_key(self):
        records = [
            RawRecord("csv", "a.csv", {"email": "a@x.com"}, {"full_name": "A One", "emails": ["a@x.com"]}, {"full_name": 0.9}),
            RawRecord("csv", "b.csv", {"email": "b@x.com"}, {"full_name": "B Two", "emails": ["b@x.com"]}, {"full_name": 0.9}),
        ]
        profiles = merge_records(records)
        self.assertEqual(len(profiles), 2)

    def test_csv_wins_over_github_for_full_name(self):
        records = [
            RawRecord("csv", "a.csv", {"email": "a@x.com"}, {"full_name": "Correct Name", "emails": ["a@x.com"]}, {"full_name": 0.9}),
            RawRecord("github", "gh", {"email": "a@x.com"}, {"full_name": "informal-handle"}, {"full_name": 0.6}),
        ]
        profiles = merge_records(records)
        self.assertEqual(profiles[0].full_name, "Correct Name")

    def test_skills_union_dedup_by_canonical_name(self):
        records = [
            RawRecord("csv", "a", {"email": "a@x.com"}, {"emails": ["a@x.com"], "skills": [{"name": "js", "confidence": 0.6, "sources": ["csv"]}]}, {}),
            RawRecord("github", "gh", {"email": "a@x.com"}, {"skills": [{"name": "JavaScript", "confidence": 0.5, "sources": ["github"]}]}, {}),
        ]
        profiles = merge_records(records)
        skills = profiles[0].skills
        self.assertEqual(len(skills), 1)
        self.assertEqual(skills[0].name, "JavaScript")
        self.assertIn("csv", skills[0].sources)
        self.assertIn("github", skills[0].sources)

    def test_empty_records_produce_no_profiles(self):
        self.assertEqual(merge_records([]), [])


class TestProjection(unittest.TestCase):
    def setUp(self):
        records = [
            RawRecord("csv", "a", {"email": "a@x.com"}, {
                "full_name": "Test Person", "emails": ["a@x.com"], "phones": ["9876543210"],
                "skills": [{"name": "python", "confidence": 0.7, "sources": ["csv"]}],
            }, {"full_name": 0.9, "emails": 0.9, "phones": 0.8}),
        ]
        self.profile = merge_records(records)[0]

    def test_default_schema_projects_all_fields(self):
        out = project(self.profile, DEFAULT_CONFIG)
        self.assertEqual(out["full_name"], "Test Person")
        self.assertIn("overall_confidence", out)

    def test_custom_config_remaps_and_normalizes(self):
        config = {
            "fields": [
                {"path": "primary_email", "from": "emails[0]", "type": "string", "required": True},
                {"path": "phone", "from": "phones[0]", "type": "string", "normalize": "E164"},
                {"path": "skills", "from": "skills[].name", "type": "string[]", "normalize": "canonical"},
            ],
            "on_missing": "null",
        }
        out = project(self.profile, config)
        self.assertEqual(out["primary_email"], "a@x.com")
        self.assertEqual(out["phone"], "+919876543210")
        self.assertEqual(out["skills"], ["Python"])

    def test_required_missing_field_raises_on_error_mode(self):
        config = {"fields": [{"path": "headline", "type": "string", "required": True}], "on_missing": "error"}
        with self.assertRaises(ProjectionError):
            project(self.profile, config)

    def test_on_missing_omit_drops_field(self):
        config = {"fields": [{"path": "headline", "type": "string", "required": False}], "on_missing": "omit"}
        out = project(self.profile, config)
        self.assertNotIn("headline", out)


class TestValidate(unittest.TestCase):
    def test_valid_output_has_no_errors(self):
        config = {"fields": [{"path": "full_name", "type": "string", "required": True}]}
        self.assertEqual(validate_output({"full_name": "X"}, config), [])

    def test_missing_required_field_flagged(self):
        config = {"fields": [{"path": "full_name", "type": "string", "required": True}], "on_missing": "error"}
        errors = validate_output({}, config)
        self.assertTrue(any("missing" in e for e in errors))

    def test_type_mismatch_flagged(self):
        config = {"fields": [{"path": "emails", "type": "string[]"}]}
        errors = validate_output({"emails": "not-a-list"}, config)
        self.assertTrue(errors)


class TestDetect(unittest.TestCase):
    def test_github_url_detected(self):
        self.assertEqual(detect_source("https://github.com/octocat").kind, "github")

    def test_linkedin_url_detected(self):
        self.assertEqual(detect_source("https://www.linkedin.com/in/someone").kind, "linkedin")

    def test_nonexistent_path_is_unknown(self):
        self.assertEqual(detect_source("/no/such/file.csv").kind, "unknown")


class TestPipelineRobustness(unittest.TestCase):
    """The constraint that matters most: garbage/missing sources must not crash the run."""

    def test_missing_file_does_not_crash(self):
        result = run_pipeline(["/no/such/file.csv"])
        self.assertEqual(result.output, [])
        self.assertTrue(result.source_warnings)

    def test_empty_sources_list(self):
        result = run_pipeline([])
        self.assertEqual(result.output, [])

    def test_malformed_json_does_not_crash(self, tmp_path="/tmp/_bad.json"):
        with open(tmp_path, "w") as f:
            f.write("{not valid json")
        result = run_pipeline([tmp_path])
        self.assertEqual(result.output, [])
        os.remove(tmp_path)


if __name__ == "__main__":
    unittest.main()
