"""Run disposable workflow fixtures against a native executable's bundled code.

This complements native executable startup smoke; it is not mouse/keyboard
automation of the running executable or Live-side acceptance.
"""
import argparse
import importlib.abc
import importlib.machinery
import importlib.util
import marshal
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


def is_bundled_library(library, package, candidates):
    resolved = Path(library).resolve()
    return resolved.is_relative_to(package.resolve()) and any(
        resolved == candidate.resolve() for candidate in candidates
    )


def main():
    from PyInstaller.archive.readers import CArchiveReader

    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--test", action="append", dest="tests",
                        help="Run a focused unittest selector instead of the full bundled suite.")
    args = parser.parse_args()
    package = args.package.resolve(strict=True)
    if package.suffix == ".app":
        executable = package / "Contents" / "MacOS" / "AbletonLibraryManager"
        internal = package / "Contents" / "Resources"
    else:
        executable = package / "AbletonLibraryManager.exe"
        internal = package / "_internal"
    if not (internal / "USER-GUIDE.md").is_file():
        raise RuntimeError("The getting started guide is missing from the package")
    audio_libraries = [
        path for path in package.rglob("*")
        if path.is_file() and path.name.lower().startswith("libsndfile")
    ]
    if not audio_libraries:
        raise RuntimeError("Bundled SoundFile native decoder is missing")
    required_licenses = {"copying", "license", "license_notes.md"}
    audio_licenses = {
        path.name.lower() for path in package.rglob("*")
        if path.is_file() and path.name.lower() in required_licenses
    }
    if required_licenses - audio_licenses:
        raise RuntimeError(
            "Bundled SoundFile/libSndFile license files are missing: "
            + ", ".join(sorted(required_licenses - audio_licenses))
        )
    archive = CArchiveReader(str(executable))
    bundled = archive.open_embedded_archive("PYZ.pyz")
    if "soundfile" not in bundled.toc:
        raise RuntimeError("SoundFile module is missing from the executable")
    playback_libraries = [
        path for path in package.rglob("*")
        if path.is_file() and path.name.lower().startswith("libportaudio")
        and "-asio" not in path.name.lower()
    ]
    if "sounddevice" not in bundled.toc or not playback_libraries:
        raise RuntimeError("Bundled in-app player (SoundDevice/PortAudio) is missing")
    for name in ("sounddevice", "portaudio"):
        if not (internal / "licenses" / name / "LICENSE").is_file():
            raise RuntimeError(f"Bundled {name} license is missing")
    if any("-asio" in path.name.lower() for path in package.rglob("*") if path.is_file()):
        raise RuntimeError("The package unexpectedly includes unused ASIO binaries")
    if "onnxruntime" not in bundled.toc or "numpy" not in bundled.toc:
        raise RuntimeError("Audio analysis runtime (ONNX Runtime/NumPy) is missing from the executable")
    if not any(path.name.lower().startswith("onnxruntime") and path.suffix.lower() in {".dll", ".pyd", ".so", ".dylib"}
               for path in package.rglob("*") if path.is_file()):
        raise RuntimeError("Bundled ONNX Runtime native library is missing")
    listening_licenses = {
        path.name.lower() for path in package.rglob("*")
        if path.is_file() and path.parent.name == "onnxruntime" and path.parent.parent.name == "licenses"
    }
    if {"license", "thirdpartynotices.txt"} - listening_licenses:
        raise RuntimeError("Bundled ONNX Runtime license files are missing")
    model = internal / "sound-listening" / "audio.int8.onnx"
    if not model.is_file() or model.stat().st_size != 38401688:
        raise RuntimeError("Bundled audio analysis model is missing or incomplete")
    if {"license", "notice.txt"} - {
        path.name.lower() for path in (internal / "licenses" / "clap-model").glob("*") if path.is_file()
    }:
        raise RuntimeError("Bundled audio analysis model license notices are missing")
    root = Path(__file__).resolve().parents[1]
    if not (internal / "audio_category_references.json").is_file():
        raise RuntimeError("Bundled audio category references are missing")
    # Build and reference generation are host tooling, not application runtime modules.
    local_names = {path.stem for path in root.glob("*.py")
                   if path.stem not in {"build_app", "generate_category_references"}}
    local_names.update({"sounddevice", "soundfile"})
    loaded = set()

    class BundleLoader(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "_sounddevice_data":
                spec = importlib.machinery.ModuleSpec(fullname, None, is_package=True)
                spec.submodule_search_locations = [str(internal / "_sounddevice_data")]
                return spec
            if fullname not in local_names:
                return None
            if fullname not in bundled.toc:
                raise ModuleNotFoundError(f"Local production module missing from bundle: {fullname}")
            return importlib.util.spec_from_loader(fullname, self)

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            module.__file__ = str(internal / (module.__name__ + ".py"))
            loaded.add(module.__name__)
            exec(bundled.extract(module.__name__), module.__dict__)

        def get_code(self, fullname):
            return bundled.extract(fullname)

    class EntryLoader(importlib.machinery.SourceFileLoader):
        def get_code(self, fullname):
            if Path(self.path).resolve() == (root / "AbletonLibraryManager.pyw").resolve():
                loaded.add("AbletonLibraryManager")
                return marshal.loads(archive.extract("AbletonLibraryManager"))
            return super().get_code(fullname)

    finder = BundleLoader()
    sys.meta_path.insert(0, finder)
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "tests"))
    sys.path.insert(0, str(internal))
    from run_tests import MainThreadTestResult
    import sound_match
    if not sound_match.verify_model_file(model):
        raise RuntimeError("Bundled audio analysis model is damaged or incomplete")
    import sounddevice
    if not is_bundled_library(sounddevice._libname, package, playback_libraries):
        raise RuntimeError(
            "Playback validation loaded a host PortAudio library instead of the bundle: "
            f"{sounddevice._libname}"
        )
    import soundfile
    decoder_path = getattr(soundfile, "_full_path", None)
    if (decoder_path is None or not is_bundled_library(decoder_path, package, audio_libraries)
            or "_libname" in vars(soundfile)):
        raise RuntimeError("Audio validation loaded a host decoder instead of bundled libsndfile")
    for variable, folder in (("TCL_LIBRARY", "_tcl_data"), ("TK_LIBRARY", "_tk_data")):
        data = internal / folder
        if data.is_dir():
            os.environ[variable] = str(data)
        else:
            print(f"No external {folder}; using host Tcl/Tk for fixtures. "
                  "Native smoke must verify embedded Tcl 9 or macOS frameworks.")
    suites = (
        "test_release_acceptance",
        "test_release_blockers",
        "test_archive_import",
        "test_bloat_cleanup",
        "test_favorite_suggestions",
        "test_playback_support",
        "test_retired_app_tags",
        "test_backup_and_undo",
        "test_rules_transactions",
        "test_live_tag_sync",
        "test_integration_workflow",
        "test_preset_routing",
        "test_serum_resource_import",
        "test_safety_stabilization",
        "test_collision_planning",
        "test_transfer_recovery",
        "test_library_jobs",
        "test_library_state",
        "test_recovery_reconciliation",
        "test_ableton_tags",
        "test_advanced_safety",
        "test_library_inspector",
        "test_tags_browser_state",
        "test_rule_suggester",
        "test_tag_evidence",
        "test_sample_types",
        "test_audio_categories",
        "test_sound_match",
        "test_review_filters",
        "test_xo_filter",
        "test_performance_log",
        "test_import_recovery_ui",
        "test_reviewed_plans",
        "test_release_ui",
        "test_foundation_ui.CompletionNotificationTests.test_home_opens_searchable_getting_started_guide",
        "test_foundation_ui.FoundationUiTests.test_getting_started_guide_fits_minimum_window",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_archives_checked_items_and_retains_failed_items",
        "test_foundation_ui.FoundationUiTests.test_verified_quarantine_updates_all_open_reviews_even_with_an_expired_callback",
        "test_foundation_ui.FoundationUiTests.test_review_refresh_removes_confirmed_missing_paths_but_keeps_unverified_choices",
        "test_foundation_ui.FoundationUiTests.test_review_refresh_starts_stops_and_reports_failure_without_losing_choices",
        "test_foundation_ui.FoundationUiTests.test_library_change_reconciles_closed_reviews_without_losing_unverified_choices",
        "test_foundation_ui.FoundationUiTests.test_new_report_keeps_pending_choices_and_unverifiable_rows_in_shared_queues",
        "test_foundation_ui.FoundationUiTests.test_partial_nested_repair_retains_failed_rows_and_their_selection",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_failed_favorite_keeps_checked_item_available",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_still_warns_before_overriding_saved_keep",
        "test_foundation_ui.FoundationUiTests.test_home_start_here_keeps_guides_without_navigation_shortcuts",
        "test_foundation_ui.FoundationUiTests.test_home_status_groups_fit_minimum_window_at_multiple_scales",
        "test_foundation_ui.FoundationUiTests.test_home_content_stays_centered_and_resizes_with_window",
        "test_foundation_ui.FoundationUiTests.test_home_can_scroll_with_wheel_over_a_guide_link",
        "test_foundation_ui.FoundationUiTests.test_home_next_step_opens_clutter_review",
        "test_foundation_ui.FoundationUiTests.test_duplicate_check_offers_near_review_and_optional_exact_scan_with_visible_stop",
        "test_foundation_ui.FoundationUiTests.test_duplicate_scan_choice_can_cancel_without_starting_or_replacing_choices",
        "test_foundation_ui.FoundationUiTests.test_duplicate_groups_keep_members_together_across_sorting_and_pages",
        "test_foundation_ui.FoundationUiTests.test_duplicate_folder_hints_sort_full_groups_and_keep_choices_at_minimum_size",
        "test_foundation_ui.FoundationUiTests.test_duplicate_folder_check_waits_stops_reports_failure_and_refreshes_without_changing_marks",
        "test_foundation_ui.FoundationUiTests.test_duplicate_exact_groups_use_keeper_not_one_catch_all_section",
        "test_foundation_ui.FoundationUiTests.test_folder_review_ignores_priorities_but_keeps_advanced_filters_and_marks",
        "test_foundation_ui.FoundationUiTests.test_folder_review_shows_protected_favorites_without_staging_them",
        "test_foundation_ui.FoundationUiTests.test_folder_favorites_filter_applies_before_pagination",
        "test_foundation_ui.FoundationUiTests.test_folder_with_only_favorites_opens_for_optional_listening",
        "test_foundation_ui.FoundationUiTests.test_review_advanced_filters_preserve_hidden_marks_and_explain_unknown_lengths",
        "test_foundation_ui.FoundationUiTests.test_review_filter_enter_applies_immediately_without_window_actions",
        "test_foundation_ui.FoundationUiTests.test_bloat_live_tagged_batch_review_rechecks_only_selected_items",
        "test_foundation_ui.FoundationUiTests.test_kick_snare_review_requires_a_keeper_choice_before_checking_archive",
        "test_foundation_ui.FoundationUiTests.test_kick_snare_review_never_checks_a_favorite_for_archive",
        "test_foundation_ui.FoundationUiTests.test_context_help_opens_from_each_workflow_without_starting_work",
        "test_foundation_ui.FoundationUiTests.test_context_help_and_primary_actions_fit_minimum_window",
        "test_foundation_ui.FoundationUiTests.test_progress_style_uses_green_colorable_elements",
        "test_foundation_ui.FoundationUiTests.test_refine_samples_navigation_and_report_progress",
        "test_foundation_ui.FoundationUiTests.test_review_workspace_switches_views_and_preserves_choices",
        "test_foundation_ui.FoundationUiTests.test_workspace_cancelled_first_duplicate_check_keeps_review_open",
        "test_foundation_ui.FoundationUiTests.test_loop_layout_summary_is_visible_and_failed_scan_cannot_be_applied",
        "test_foundation_ui.FoundationUiTests.test_clutter_report_is_only_in_refine_and_can_be_stopped_there",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_keyboard_selects_and_checks_without_archiving",
        "test_foundation_ui.FoundationUiTests.test_confirmation_starts_on_cancel_and_tabs_in_visible_order",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_auditions_one_selected_item_and_stops",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_bounds_reason_column_without_show_in_folder",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_auto_play_follows_selection_without_changing_archive_checks",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_sorts_learned_word_categories_without_losing_checks",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_sorts_lengths_across_pages_without_losing_choices",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_keeps_scroll_when_marking_a_sorted_list",
        "test_foundation_ui.FoundationUiTests.test_library_sorting_uses_all_pages_and_preserves_selection",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_buttons_remain_visible_at_minimum_size",
        "test_foundation_ui.FoundationUiTests.test_sample_reviews_can_minimize_without_a_grab_and_keep_owner_blocked",
        "test_foundation_ui.FoundationUiTests.test_clutter_tag_and_placement_handoffs_keep_marks_and_restore_owner",
        "test_foundation_ui.FoundationUiTests.test_clutter_priorities_edit_filter_sort_full_results_and_preserve_marks",
        "test_foundation_ui.FoundationUiTests.test_clutter_review_omits_saved_favorites_even_in_an_older_report",
        "test_foundation_ui.FoundationUiTests.test_review_priorities_can_be_saved_before_any_report_without_scanning",
        "test_foundation_ui.FoundationUiTests.test_clutter_priority_editor_fits_minimum_size_and_can_reset_or_cancel",
        "test_foundation_ui.FoundationUiTests.test_duplicate_priorities_keep_near_partners_visible_and_exact_marks_unchanged",
        "test_foundation_ui.FoundationUiTests.test_bloat_hub_primary_actions_fit_minimum_window_at_multiple_scales",
        "test_foundation_ui.FoundationUiTests.test_bloat_hub_offers_report_and_resume",
        "test_foundation_ui.CompletionNotificationTests.test_clutter_report_starts_directly_without_a_mode_choice",
        "test_foundation_ui.FoundationUiTests.test_choice_review_fits_minimum_window_at_multiple_scales",
        "test_foundation_ui.FoundationUiTests.test_clutter_preview_actions_fit_at_minimum_size",
        "test_foundation_ui.FoundationUiTests.test_replacement_quarantine_preview_fits_minimum_size_and_cancel_keeps_choices",
        "test_foundation_ui.FoundationUiTests.test_clutter_preview_with_only_skips_can_choose_another_folder",
        "test_foundation_ui.FoundationUiTests.test_review_paging_and_recovery_actions_fit_together_at_high_dpi",
        "test_foundation_ui.FoundationUiTests.test_review_omits_history_action_without_erasing_saved_decisions",
        "test_foundation_ui.FoundationUiTests.test_checked_blacklist_matches_move_through_real_preview",
        "test_foundation_ui.FoundationUiTests.test_saved_bloat_decisions_can_be_removed_from_manager",
        "test_foundation_ui.FoundationUiTests.test_bloat_review_favorite_selected_protects_item",
        "test_foundation_ui.FoundationUiTests.test_xo_destination_verification_keeps_ui_responsive_and_can_be_cancelled",
        "test_foundation_ui.FoundationUiTests.test_rule_builder_hides_pattern_until_advanced_without_changing_saved_rule",
        "test_foundation_ui.FoundationUiTests.test_rules_can_include_exclusions_as_a_rules_section",
        "test_foundation_ui.FoundationUiTests.test_import_only_shows_export_after_preview_and_cancel_while_running",
        "test_foundation_ui.FoundationUiTests.test_confirmation_buttons_fit_full_labels_at_multiple_scales",
        "test_housekeeping",
        "test_build_info.BuildInfoTests.test_hash_captures_source_bytes_and_filenames",
        "test_build_info.BuildInfoTests.test_build_identity_captures_hash_and_metadata",
        "test_build_info.BuildInfoTests.test_source_run_is_identified_as_development",
        "test_build_info.BuildInfoTests.test_packaged_identity_and_missing_or_invalid_metadata",
        "test_performance_regressions",
        "test_index_reconciliation",
        "test_asset_paging",
        "test_discovery_filters",
        "test_learning_foundation",
        "test_release_safety",
    )
    # Accumulated Tk roots affect this layout fixture; retain its checks in a fresh interpreter.
    isolated_suites = () if args.tests else (
        "test_foundation_ui.FoundationUiTests.test_xo_simple_scan_loop_filter_and_failed_rescan_disable_build",
    )
    try:
        with tempfile.TemporaryDirectory() as test_state:
            import library_jobs
            isolated_coordinator = library_jobs.LibraryJobCoordinator(
                Path(test_state) / "library_jobs.lock"
            )
            with mock.patch.object(library_jobs, "coordinator", isolated_coordinator):
                with mock.patch.object(importlib.machinery, "SourceFileLoader", EntryLoader):
                    suite = unittest.defaultTestLoader.loadTestsFromNames(args.tests or suites)
                    if not args.tests:
                        host_build = "test_release_safety.ReleaseSafetyTests.test_build_uses_new_output_without_killing_apps_or_removing_existing_data"
                        def runtime_cases(tests):
                            for test in tests:
                                if isinstance(test, unittest.TestSuite):
                                    yield from runtime_cases(test)
                                elif test.id() != host_build:
                                    yield test
                        suite = unittest.TestSuite(runtime_cases(suite))
                        print("Build compiler fixtures run from source, not against packaged dependency metadata.")
                    result = unittest.TextTestRunner(
                        verbosity=1, resultclass=MainThreadTestResult,
                    ).run(suite)
        required = {
            "AbletonLibraryManager", "ableton_tags", "archive_import", "audio_duration", "sorter_engine", "tab_tags",
            "learned_words", "word_picker",
            "live_tag_batch", "tab_experimental", "rule_suggester", "tag_evidence",
            "sound_match", "sound_match_dialog", "review_filters",
            "audio_categories", "sample_types", "favorite_suggestions", "review_choices", "clutter_priorities",
            "xo_filter", "serum_presets", "live_racks", "tag_review_dialog",
            "library_jobs",
            "library_state",
            "performance_log",
            "housekeeping", "build_info",
        }
        missing = required - loaded if not args.tests else set()
        if missing:
            raise RuntimeError(f"Required bundled modules were not exercised: {sorted(missing)}")
        print(f"Exercised {len(loaded)} production modules from the executable: {', '.join(sorted(loaded))}")
        isolated_ok = True
        for selector in isolated_suites:
            print(f"Running isolated bundled layout fixture: {selector}", flush=True)
            completed = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), str(package), "--test", selector],
                check=False,
            )
            isolated_ok = completed.returncode == 0 and isolated_ok
        return 0 if result.wasSuccessful() and isolated_ok else 1
    finally:
        sys.meta_path.remove(finder)


if __name__ == "__main__":
    sys.exit(main())
