"""Run required Bash 3.2 cases, failing on skips and empty/incomplete selection."""
import argparse
import os
import sys
import unittest
from pathlib import Path

CASES = (
    "test_sql_review_sources_bash32.Bash32Sources.test_committed_publish_diff_and_carry",
    "test_adr_scan.Bash32Scan.test_next_list_check_under_bash32",
    "test_cloudflare_web_search.Bash32.test_request_shape_auth_on_stdin_and_output",
    "test_cloudflare_web_search.Bash32.test_text_output_and_v4_envelope",
    "test_cloudflare_web_search.Bash32.test_local_validation_never_calls_the_api",
    "test_cloudflare_web_search.Bash32.test_missing_or_unsafe_credentials_exit_3",
    "test_cloudflare_web_search.Bash32.test_api_errors_report_cloudflare_message_and_hints",
    "test_pi_dispatch.Bash32.test_offline_contracts",
    "test_pi_review_rescue.Bash32.test_offline_contracts",
    "test_installed_hooks.Bash32BusyBoxFallback.test_prompt_fallbacks_gate_without_jq_or_python",
    "test_installed_hooks.Bash32BusyBoxFallback.test_escaped_input",
    "test_cc_agent_teams_check_config.Bash32BusyBox.test_enable_disable_check_under_bash32",
    "test_redhat_setup.Bash32Bitwarden.test_bitwarden_text_field",
    "test_redhat_setup.Bash32Bitwarden.test_bitwarden_hidden_field",
    "test_redhat_setup.Bash32Bitwarden.test_bitwarden_notes_win_over_field",
    "test_redhat_setup.Bash32Bitwarden.test_bitwarden_empty_field_exits_3",
    "test_redhat_setup.Bash32Bitwarden.test_bitwarden_missing_or_wrong_field_exits_3",
    "test_redhat_sops.Bash32Sops.test_source_found_empty_failure_missing",
    "test_redhat_sops.Bash32Sops.test_started_before_file_exists_store_without_bw_and_check",
    "test_redhat_sops.Bash32Sops.test_store_empty_failure_and_symlink_replacement",
    "test_redhat_sops.Bash32Sops.test_bitwarden_seed_notes_and_custom_field",
    "test_redhat_sops.Bash32Sops.test_path_override_order_filter_and_preflight_tools",
    "test_redhat_sops.Bash32Sops.test_guard_direct_decrypt_denied_only_for_token_file",
    "test_redhat_fetch.Bash32Fetch.test_direct_html_and_html_single_without_credentials",
    "test_redhat_fetch.Bash32Fetch.test_block_or_invalid_html_falls_back_to_source",
    "test_redhat_fetch.Bash32Fetch.test_closed_product_falls_back_to_index_and_missing_credential",
    "test_redhat_fetch.Bash32Fetch.test_source_failure_falls_back_to_index",
    "test_redhat_fetch.Bash32Fetch.test_subscriber_only_valid_fresh_token_is_entitlement",
    "test_redhat_fetch.Bash32Fetch.test_stale_cached_bearer_recovers_after_refresh",
    "test_redhat_fetch.Bash32Fetch.test_failed_fresh_exchange_or_retry_does_not_blame_entitlement",
    "test_redhat_fetch.Bash32Fetch.test_index_empty_or_subscriber_only_and_refresh_recovery",
    "test_redhat_sops_setup.Bash32Setup.test_install_preview_platform_packages_and_binary",
    "test_redhat_sops_setup.Bash32Setup.test_install_failures_preserve_existing_binary",
    "test_redhat_sops_setup.Bash32Setup.test_install_unsupported_arch_fails_before_actions",
    "test_redhat_sops_setup.Bash32Setup.test_identity_paths_reuse_and_private_output",
    "test_redhat_sops_setup.Bash32Setup.test_identity_symlink_failure_and_ambiguous_recipient",
    "test_redhat_sops_setup.Bash32Setup.test_store_without_recipient_initializes_before_hidden_paste",
    "test_redhat_sops_setup.Bash32Setup.test_tpm_detection_and_generation_with_offline_device",
)


def run_suite(suite, *, stream=sys.stderr, expected_count=None):
    selected = suite.countTestCases()
    if selected == 0 or (expected_count is not None and selected != expected_count):
        print(f"Invalid portability selection: {selected} cases", file=stream)
        return False
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    print(f"Executed {result.testsRun} portability cases; skipped {len(result.skipped)}", file=stream)
    return (result.wasSuccessful() and not result.skipped and
            result.testsRun == selected and not result.expectedFailures)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", metavar="DIRECTORY", help="download verified jq and pull the pinned image")
    parser.add_argument("--runtime", choices=("docker", "podman"))
    args = parser.parse_args()
    if args.runtime:
        os.environ["BASH32_CONTAINER_RUNTIME"] = args.runtime
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    if args.prepare:
        from bash32_fixture import prepare
        prepare(args.runtime or "docker", Path(args.prepare))
        return 0
    suite = unittest.defaultTestLoader.loadTestsFromNames(CASES)
    return 0 if run_suite(suite, expected_count=len(CASES)) else 1


if __name__ == "__main__":
    sys.exit(main())
