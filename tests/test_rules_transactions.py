import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import sorter_engine
import tab_matrix


class RulesTransactionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "profile.json"
        for name in (
            "BPM_RANGES", "DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS",
            "IGNORED_DIRECTORIES", "SMART_LEARNING_ENABLED", "LEARNING_COUNTS",
            "LEARNED_RULE_CANDIDATES", "RULE_METADATA", "LOOP_LAYOUT",
            "LOOP_ROLE_HINTS", "LOOP_ROLE_CANDIDATES",
        ):
            patcher = mock.patch.object(sorter_engine, name, copy.deepcopy(getattr(sorter_engine, name)))
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (
            ("CONFIG_FILE", str(self.config)),
            ("CONFIG_BACKUP_DIR", str(self.root / "backups")),
        ):
            patcher = mock.patch.object(sorter_engine, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        data = sorter_engine._default_config()
        data["DRUM_KEYWORDS"] = {"kick": "Kicks"}
        data["XO_CUSTOM_TYPES"] = {"Keep": ["preserved"]}
        data["RULE_METADATA"] = {"kick": {"enabled": True, "priority": 7, "exclude": ["test"]}}
        sorter_engine._write_config(data, create_backup=False)
        sorter_engine.load_external_config()
        self.before = self.config.read_bytes()
        self.memory = self.snapshot()
        self.errors = self.patch(tab_matrix.messagebox, "showerror")
        self.success = self.patch(tab_matrix.messagebox, "showinfo")
        self.refresh = self.patch(tab_matrix, "refresh_matrix_data")
        self.patch(tab_matrix, "_status_label_ref", None)

    def patch(self, owner, name, *args, **kwargs):
        patcher = mock.patch.object(owner, name, *args, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def snapshot(self):
        return copy.deepcopy({
            key: getattr(sorter_engine, key) for key in (
                "DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS",
                "IGNORED_DIRECTORIES", "LOOP_LAYOUT", "RULE_METADATA",
                "LOOP_ROLE_HINTS", "LOOP_ROLE_CANDIDATES",
            )
        })

    def test_existing_pattern_requires_explicit_replacement_and_rechecks_after_confirmation(self):
        popup, token, folder, formula, custom = (mock.Mock() for _ in range(5))
        token.get.return_value = "kick"
        folder.get.return_value = "Snares"
        custom.get.return_value = True

        def confirm(*args):
            self.assertIn("replac", args[2].lower())
            self.assertIn("Kicks", args[2])
            sorter_engine.DRUM_KEYWORDS["kick"] = "Changed elsewhere"
            return True

        with mock.patch.object(tab_matrix.tk, "Frame"), \
                mock.patch.object(tab_matrix.tk, "Button") as button, \
                mock.patch.object(tab_matrix, "ask_confirm", side_effect=confirm), \
                mock.patch.object(tab_matrix.messagebox, "showwarning") as warning, \
                mock.patch.object(sorter_engine, "add_rule_with_smart_priority") as save:
            tab_matrix.build_builder_action_buttons(popup, token, folder, formula, custom)
            button.call_args_list[-1].kwargs["command"]()
        save.assert_not_called()
        warning.assert_called_once()

    def test_stale_disk_refusal_offers_reload_without_retrying_or_closing_builder(self):
        popup, token, folder, formula, custom = (mock.Mock() for _ in range(5))
        token.get.return_value = "snare"
        folder.get.return_value = "Snares"
        custom.get.return_value = True
        stale = "Sorting rules changed outside this review. Refresh the rules and review the change again. No rule was saved."

        with mock.patch.object(tab_matrix.tk, "Frame"), \
                mock.patch.object(tab_matrix.tk, "Button") as button, \
                mock.patch.object(tab_matrix, "ask_confirm", side_effect=[True, False]) as confirm, \
                mock.patch.object(sorter_engine, "add_rule_with_smart_priority", side_effect=ValueError(stale)) as save, \
                mock.patch.object(sorter_engine, "load_external_config") as reload:
            tab_matrix.build_builder_action_buttons(popup, token, folder, formula, custom)
            button.call_args_list[-1].kwargs["command"]()
        save.assert_called_once()
        reload.assert_not_called()
        popup.destroy.assert_not_called()
        self.assertIn(stale, confirm.call_args.args[2])
        self.assertEqual("Reload rules", confirm.call_args.args[3])

    def test_stale_disk_refusal_reloads_only_after_explicit_choice(self):
        stale = "Sorting rules changed outside this review. Refresh the rules and review the change again. No rule was saved."
        anchor = mock.Mock()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True), \
                mock.patch.object(sorter_engine, "load_external_config") as reload, \
                mock.patch.object(sorter_engine, "CONFIG_LOAD_ERROR", None):
            tab_matrix._show_rule_update_error(anchor, ValueError(stale))
        reload.assert_called_once()
        self.refresh.assert_called_once()

    def test_failed_rule_reload_keeps_review_open_and_reports_failure(self):
        stale = "Rules or profile changed during review. Retry with current settings."
        anchor = mock.Mock()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True) as confirm, \
                mock.patch.object(sorter_engine, "load_external_config", side_effect=OSError("read denied")):
            tab_matrix._show_rule_update_error(anchor, ValueError(stale))
        self.assertEqual("Reload rules", confirm.call_args.args[3])
        self.refresh.assert_not_called()
        self.errors.assert_called_once()
        self.assertIn("read denied", self.errors.call_args.args[1])

    def test_external_rule_target_and_metadata_edits_refuse_all_priority_mutations(self):
        baseline = json.loads(self.before)
        baseline["DRUM_KEYWORDS"]["snare"] = "Snares"
        baseline["RULE_METADATA"]["snare"] = {"enabled": True, "priority": 2, "exclude": []}
        operations = (
            ("add", lambda: sorter_engine.add_rule_with_smart_priority("hat", "Hats")),
            ("move", lambda: sorter_engine.move_rule("snare", -1)),
            ("metadata", lambda: sorter_engine.set_rule_metadata("kick", enabled=False)),
        )
        for edit in ("target", "metadata"):
            for name, operation in operations:
                with self.subTest(edit=edit, operation=name):
                    self.config.write_text(json.dumps(baseline), encoding="utf-8")
                    sorter_engine.load_external_config()
                    reviewed = self.snapshot()
                    changed = copy.deepcopy(baseline)
                    if edit == "target":
                        changed["DRUM_KEYWORDS"]["kick"] = "External"
                    else:
                        changed["RULE_METADATA"]["kick"]["priority"] = 99
                    external = json.dumps(changed).encode("utf-8")
                    self.config.write_bytes(external)
                    with self.assertRaisesRegex(ValueError, "changed outside this review"):
                        operation()
                    self.assertEqual(external, self.config.read_bytes())
                    self.assertEqual(reviewed, self.snapshot())

    def test_publication_boundary_external_edit_refuses_all_priority_mutations(self):
        baseline = json.loads(self.before)
        baseline["DRUM_KEYWORDS"]["snare"] = "Snares"
        baseline["RULE_METADATA"]["snare"] = {"enabled": True, "priority": 2, "exclude": []}
        operations = (
            ("add", lambda: sorter_engine.add_rule_with_smart_priority("hat", "Hats")),
            ("move", lambda: sorter_engine.move_rule("snare", -1)),
            ("metadata", lambda: sorter_engine.set_rule_metadata("kick", enabled=False)),
        )
        original_write = sorter_engine._write_config
        for name, operation in operations:
            with self.subTest(operation=name):
                self.config.write_text(json.dumps(baseline), encoding="utf-8")
                sorter_engine.load_external_config()
                reviewed = self.snapshot()
                changed = copy.deepcopy(baseline)
                changed["DRUM_KEYWORDS"]["kick"] = "External"
                external = json.dumps(changed).encode("utf-8")

                def external_edit_then_write(*args, **kwargs):
                    self.config.write_bytes(external)
                    return original_write(*args, **kwargs)

                with mock.patch.object(sorter_engine, "_write_config", side_effect=external_edit_then_write):
                    with self.assertRaisesRegex(ValueError, "changed"):
                        operation()
                self.assertEqual(external, self.config.read_bytes())
                self.assertEqual(reviewed, self.snapshot())

    def test_empty_custom_rule_shows_guidance_instead_of_saving(self):
        popup = mock.Mock()
        token = mock.Mock()
        token.get.return_value = ""
        folder = mock.Mock()
        folder.get.return_value = ""
        formula = mock.Mock()
        formula.cget.return_value = "[Enter scan keyword above]"
        custom = mock.Mock()
        custom.get.return_value = False
        with mock.patch.object(tab_matrix.tk, "Frame"), \
                mock.patch.object(tab_matrix.tk, "Button") as button, \
                mock.patch.object(tab_matrix.messagebox, "showwarning") as warning, \
                mock.patch.object(sorter_engine, "add_rule_with_smart_priority") as save:
            tab_matrix.build_builder_action_buttons(popup, token, folder, formula, custom)
            button.call_args_list[-1].kwargs["command"]()
        warning.assert_called_once()
        self.assertIn("filename clue", warning.call_args.args[1])
        save.assert_not_called()

    def test_bulk_hide_targets_the_active_library_and_is_atomic_on_ambiguity(self):
        data = json.loads(self.config.read_text(encoding="utf-8"))
        active = str(self.root / "active")
        other = str(self.root / "other")
        data["LEARNED_RULE_CANDIDATES"] = [
            {"token": "clap", "target": "Claps", "status": "pending", "library_root": other},
            {"token": "clap", "target": "Claps", "status": "pending", "library_root": active},
            {"token": "hat", "target": "Hi-Hats", "status": "pending", "library_root": active},
        ]
        sorter_engine._write_config(data, create_backup=False)
        sorter_engine.review_learning_candidates(
            (("clap", "Claps"), ("hat", "Hi-Hats")), "rejected", library_root=active,
        )
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(["pending", "rejected", "rejected"],
                         [item["status"] for item in saved["LEARNED_RULE_CANDIDATES"]])
        self.assertEqual(data["DRUM_KEYWORDS"], saved["DRUM_KEYWORDS"])
        self.assertEqual(data["RULE_METADATA"], saved["RULE_METADATA"])
        sorter_engine.restore_quarantined_suggestion("one-shot", "clap", "Claps", active)
        restored = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual("stale", restored["LEARNED_RULE_CANDIDATES"][1]["status"])
        restored["LEARNED_RULE_CANDIDATES"][1]["status"] = "pending"
        restored["LEARNED_RULE_CANDIDATES"].append(
            {"token": "clap", "target": "Claps", "status": "pending", "library_root": active}
        )
        sorter_engine._write_config(restored, create_backup=False)
        before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, "multiple matching records"):
            sorter_engine.review_learning_candidates(
                (("clap", "Claps"),), "rejected", library_root=active,
            )
        self.assertEqual(before, self.config.read_bytes())

    def import_profile(self, data):
        profile = self.root / "import.json"
        profile.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(tab_matrix.filedialog, "askopenfilename", return_value=str(profile)), mock.patch.object(
            tab_matrix.messagebox, "askyesno", return_value=True
        ):
            tab_matrix.execute_profile_json_import(None)

    def test_import_write_failure_preserves_memory_disk_and_never_reports_success(self):
        with mock.patch.object(sorter_engine.os, "replace", side_effect=OSError("disk full")):
            self.import_profile({
                "DRUM_KEYWORDS": {"new": "New"},
                "SYNTH_EXTS": {".new": "New Presets"},
                "NATIVE_EXTS": {".test": "New Racks"},
                "IGNORED_DIRECTORIES": ["New Skip"],
            })
        self.assertEqual(self.before, self.config.read_bytes())
        self.assertEqual(self.memory, self.snapshot())
        self.errors.assert_called_once()
        self.success.assert_not_called()
        self.refresh.assert_not_called()
        self.assertEqual([], list(self.root.glob(".library-config-*.tmp")))

    def test_import_success_persists_before_publishing_and_preserves_unrelated_data(self):
        writer = sorter_engine._write_config
        def verify_before_publish(data, **kwargs):
            self.assertEqual(self.memory, self.snapshot())
            writer(data, **kwargs)
        with mock.patch.object(sorter_engine, "_write_config", side_effect=verify_before_publish):
            self.import_profile({"DRUM_KEYWORDS": {"new": "New"}, "IGNORED_DIRECTORIES": ["New Skip"]})
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual({"kick": "Kicks", "new": "New"}, sorter_engine.DRUM_KEYWORDS)
        self.assertEqual(saved["DRUM_KEYWORDS"], sorter_engine.DRUM_KEYWORDS)
        self.assertEqual({"Keep": ["preserved"]}, saved["XO_CUSTOM_TYPES"])
        self.assertEqual(7, saved["RULE_METADATA"]["kick"]["priority"])
        self.assertIn("New Skip", sorter_engine.IGNORED_DIRECTORIES)
        self.success.assert_called_once()
        self.errors.assert_not_called()
        self.refresh.assert_called_once()

    def test_other_staged_rule_actions_leave_state_unchanged_on_failure(self):
        edits = (
            lambda data: data["DRUM_KEYWORDS"].pop("kick"),
            lambda data: data["DRUM_KEYWORDS"].update(kick="Changed"),
            lambda data: data["SYNTH_EXTS"].update({".new": "New"}),
            lambda data: data["NATIVE_EXTS"].clear(),
            lambda data: data.update(LOOP_LAYOUT=["key"]),
            lambda data: data["DRUM_KEYWORDS"].update(default="Default"),
        )
        for edit in edits:
            with self.subTest(edit=edit), mock.patch.object(
                sorter_engine, "_write_config", side_effect=OSError("permission denied")
            ):
                self.assertFalse(tab_matrix._sync_config_state("Saved", edit))
                self.assertEqual(self.memory, self.snapshot())
                self.assertEqual(self.before, self.config.read_bytes())
        self.refresh.assert_not_called()

    def test_invalid_import_never_publishes_or_saves(self):
        for data in (
            {"DRUM_KEYWORDS": {"[": "Invalid expression"}},
            {"DRUM_KEYWORDS": {"valid": 42}},
            {"DRUM_KEYWORDS": []},
            {"SYNTH_EXTS": {".test": "Test"}, "IGNORED_DIRECTORIES": [42]},
        ):
            with self.subTest(data=data):
                self.import_profile(data)
                self.assertEqual(self.memory, self.snapshot())
                self.assertEqual(self.before, self.config.read_bytes())
        self.success.assert_not_called()
        self.refresh.assert_not_called()

    def test_external_change_during_staging_is_not_overwritten(self):
        external = self.before + b"\n"
        def edit(data):
            data["DRUM_KEYWORDS"]["new"] = "New"
            self.config.write_bytes(external)
        self.assertFalse(tab_matrix._sync_config_state("Saved", edit))
        self.assertEqual(external, self.config.read_bytes())
        self.assertEqual(self.memory, self.snapshot())
        self.errors.assert_called_once()

    def test_successful_layout_change_preserves_rule_metadata(self):
        self.assertTrue(tab_matrix._sync_config_state("Layout saved", lambda data: data.update(LOOP_LAYOUT=["key"])))
        self.assertEqual(["key"], sorter_engine.LOOP_LAYOUT)
        self.assertEqual(self.memory["RULE_METADATA"], sorter_engine.RULE_METADATA)
        self.assertEqual(["key"], json.loads(self.config.read_text())["LOOP_LAYOUT"])

    def test_successful_add_change_delete_and_default_restore_publish_saved_rules(self):
        edits = (
            lambda data: data["SYNTH_EXTS"].update({".new": "New"}),
            lambda data: data["DRUM_KEYWORDS"].update(kick="Changed"),
            lambda data: data["DRUM_KEYWORDS"].pop("kick"),
            lambda data: data["DRUM_KEYWORDS"].update(kick="Kicks"),
        )
        for edit in edits:
            with self.subTest(edit=edit):
                self.assertTrue(tab_matrix._sync_config_state("Saved", edit))
                saved = json.loads(self.config.read_text(encoding="utf-8"))
                self.assertEqual(saved["DRUM_KEYWORDS"], sorter_engine.DRUM_KEYWORDS)
                self.assertEqual(saved["SYNTH_EXTS"], sorter_engine.SYNTH_EXTS)
                self.assertEqual({"Keep": ["preserved"]}, saved["XO_CUSTOM_TYPES"])
        self.errors.assert_not_called()

    def test_reset_defaults_preserves_quarantine_and_can_restore_backup(self):
        data = json.loads(self.before)
        data["LOOP_ROLE_HINTS"] = {"nebula": "Vocals"}
        data["LEARNED_RULE_CANDIDATES"] = [
            {"token": "quasar", "target": "Snares", "status": "approved"},
            {"token": "aurora", "target": "Kicks", "status": "rejected"},
        ]
        data["LOOP_ROLE_CANDIDATES"] = [
            {
                "token": "nebula", "target": "Vocals", "status": "approved",
                "library_root": str(self.root), "count": 20, "evidence_total": 20,
                "examples": [], "min_files": 20, "min_share": 0.95,
            },
            {
                "token": "orion", "target": "Vocals", "status": "removed",
                "library_root": str(self.root), "count": 20, "evidence_total": 20,
                "examples": [], "min_files": 20, "min_share": 0.95,
            },
        ]
        data["LOOP_LAYOUT"] = ["role", "key"]
        sorter_engine._write_config(data, create_backup=False)
        sorter_engine.load_external_config()
        self.assertTrue(tab_matrix._sync_config_state("Reset", tab_matrix._reset_sorting_rules))
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        defaults = sorter_engine._default_config()
        for key in ("DRUM_KEYWORDS", "SYNTH_EXTS", "NATIVE_EXTS", "RULE_METADATA", "LOOP_ROLE_HINTS"):
            self.assertEqual(defaults[key], saved[key])
        self.assertEqual(["stale", "rejected"], [item["status"] for item in saved["LEARNED_RULE_CANDIDATES"]])
        self.assertEqual(["stale", "removed"], [item["status"] for item in saved["LOOP_ROLE_CANDIDATES"]])
        self.assertEqual(data["LOOP_LAYOUT"], saved["LOOP_LAYOUT"])
        self.assertEqual(data["XO_CUSTOM_TYPES"], saved["XO_CUSTOM_TYPES"])
        sorter_engine.restore_config_backup(sorter_engine.list_config_backups()[0])
        self.assertEqual(data, json.loads(self.config.read_text(encoding="utf-8")))
        self.assertEqual({"nebula": "Vocals"}, sorter_engine.LOOP_ROLE_HINTS)

    def test_restore_rules_survives_routine_saves_and_keeps_other_settings(self):
        data = json.loads(self.before)
        data["LOOP_ROLE_HINTS"] = {"nebula": "Vocals"}
        data["LEARNED_RULE_CANDIDATES"] = [{"token": "quasar", "target": "Snares", "status": "approved"}]
        sorter_engine._write_config(data, create_backup=False)
        sorter_engine.load_external_config()
        with mock.patch.object(tab_matrix, "ask_confirm", return_value=True), \
                mock.patch.object(tab_matrix, "rescan_suggestions"):
            self.assertTrue(tab_matrix.reset_all_rules(None))
        for index in range(sorter_engine.CONFIG_BACKUP_LIMIT + 2):
            self.assertTrue(tab_matrix._sync_config_state(
                "Saved", lambda d, i=index: d.update(IGNORED_DIRECTORIES=[f"Skip {i}"])))
        choices = sorter_engine.rule_backups()
        self.assertEqual(1, len(choices), "Only rule sets that differ from now are offered, once each.")
        self.assertTrue(choices[0]["before_reset"])
        self.assertEqual({"sound_rules": 1, "loop_clues": 1, "approved_suggestions": 1}, choices[0]["summary"])
        restored = sorter_engine.restore_rules_from_backup(choices[0]["path"])
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(1, restored["sound_rules"])
        self.assertEqual({"kick": "Kicks"}, saved["DRUM_KEYWORDS"])
        self.assertEqual({"nebula": "Vocals"}, sorter_engine.LOOP_ROLE_HINTS)
        self.assertEqual("approved", saved["LEARNED_RULE_CANDIDATES"][0]["status"])
        self.assertNotIn("stale_reason", saved["LEARNED_RULE_CANDIDATES"][0])
        self.assertIn(f"Skip {sorter_engine.CONFIG_BACKUP_LIMIT + 1}", saved["IGNORED_DIRECTORIES"])
        after = sorter_engine.rule_backups()
        self.assertTrue(after, "The rules from just before the restore can be brought back.")
        self.assertTrue(all(not item["before_reset"] for item in after))

    def test_restore_marks_loop_clues_missing_from_the_backup_as_stale(self):
        sorter_engine.backup_config()
        backup = sorter_engine.list_config_backups()[0]
        data = json.loads(self.config.read_text(encoding="utf-8"))
        data["LOOP_ROLE_HINTS"] = {"nebula": "Vocals"}
        data["LOOP_ROLE_CANDIDATES"] = [{
            "token": "nebula", "target": "Vocals", "status": "approved",
            "library_root": str(self.root), "count": 3, "evidence_total": 3,
            "examples": [], "min_files": 3, "min_share": 0.9,
        }]
        sorter_engine._write_config(data, create_backup=False)
        sorter_engine.load_external_config()

        sorter_engine.restore_rules_from_backup(backup)

        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual({}, saved["LOOP_ROLE_HINTS"])
        self.assertEqual("stale", saved["LOOP_ROLE_CANDIDATES"][0]["status"])

    def test_reset_write_failure_preserves_rules(self):
        with mock.patch.object(sorter_engine, "_write_config", side_effect=OSError("disk full")):
            self.assertFalse(tab_matrix._sync_config_state("Reset", tab_matrix._reset_sorting_rules))
        self.assertEqual(self.before, self.config.read_bytes())
        self.assertEqual(self.memory, self.snapshot())
        self.errors.assert_called_once()


if __name__ == "__main__":
    unittest.main()
