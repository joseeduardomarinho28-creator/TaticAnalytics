"""The TA-246 comparison script and Colab notebook, on a synthetic clip with fake detectors."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parents[1]
NOTEBOOK = ROOT / "notebooks" / "ta246_quadros_repetidos_colab.ipynb"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import compare_repeated_frames as script
import test_repeated_frames as repeated

from pipeline_cli import build_parser
from possession_timeline import Possession


class CompareRunsTest(unittest.TestCase):
    def setUp(self) -> None:
        # Reuse the clip, calibration and pipeline run of the TA-246 tests.
        self.base = repeated.SkipRepeatedFramesTest("test_a_pause_gives_the_same_bytes")
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.addCleanup(self.base.tearDown)
        self.base._prepare(repeated._converted(64))
        self.root = self.base.root
        self.without = self._run("sem-opcao", skip=False)
        self.with_option = self._run("com-opcao", skip=True)

    def _run(self, name: str, *, skip: bool) -> Path:
        folder = self.root / name
        folder.mkdir()
        self.base._run(
            f"{name}/tracking.json",
            skip_repeated_frames=skip,
            summary_json=folder / "summary.json",
        )
        (folder / "execucao.log").write_text("log\n", encoding="utf-8")
        return folder

    def test_compares_the_same_images_and_the_whole_runs(self) -> None:
        result = script.compare(self.without, self.with_option, self.base.video, 40, None)
        whole = result["whole_clip"]
        self.assertEqual((80, 64), (whole["sem-opcao"]["frames"], whole["com-opcao"]["frames"]))
        self.assertEqual(64, whole["sem-opcao"]["shared_frames"])
        self.assertEqual(64, whole["com-opcao"]["shared_frames"])
        self.assertEqual((30.0, 24.0), tuple(whole[n]["frame_rate"] for n in whole))
        self.assertEqual(40, result["until_40"]["sem-opcao"]["frames"])
        self.assertEqual(32, result["until_40"]["com-opcao"]["frames"])
        self.assertEqual(16, result["whole_clip_only"]["com-opcao"]["repeated_skipped"])
        self.assertIn("player_step_distance_m", script.format_table(result))

    def test_possession_is_read_at_the_last_frame_of_each_stretch(self) -> None:
        run = script.read_run(self.with_option, self.base.video, skipped=True)
        timeline = {n: Possession(n / 100, 0.0, 1) for n in range(1, 65)}
        row = script.measure(run, set(run["original"]), 40, timeline)
        self.assertEqual(0.32, row["possession_team_1_s"])

    def test_refuses_swapped_runs_and_a_lost_map(self) -> None:
        with self.assertRaisesRegex(ValueError, "was not made"):
            script.compare(self.with_option, self.without, self.base.video, None, None)
        with self.assertRaisesRegex(ValueError, "--until"):
            script.compare(self.without, self.with_option, self.base.video, 500, None)
        next(self.with_option.glob("*.frame_map.json")).unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            script.compare(self.without, self.with_option, self.base.video, None, None)

    def _summary(self, folder: Path, change) -> None:
        """Rewrite a summary with ``change`` applied, then restore it."""
        path = folder / "summary.json"
        original = path.read_text(encoding="utf-8")
        self.addCleanup(path.write_text, original, encoding="utf-8")
        summary = json.loads(original)
        change(summary)
        path.write_text(json.dumps(summary), encoding="utf-8")

    def _compare_error(self) -> str:
        args = ["compare", "--video", str(self.base.video), "--no-possession"]
        args += ["--without", str(self.without), "--with", str(self.with_option)]
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(2, script.main(args))
        return errors.getvalue()

    def test_bad_summary_values_give_a_clean_error(self) -> None:
        path = self.with_option / "summary.json"
        original = path.read_text(encoding="utf-8")
        changes = {
            "omitted list": lambda s: s["export_rules"].update(omitted=[]),
            "null jumps": lambda s: s["export_rules"]["omitted"].update(speed_jump=None),
            "text counter": lambda s: s.update(resumed_frames="0\x1b[2J"),
            "bool counter": lambda s: s["team_classification"].update(omitted_tracks=True),
            "negative time": lambda s: s["timings"].update(elapsed_seconds=-1),
            "nan time": lambda s: s["timings"].update(elapsed_seconds=float("nan")),
            "nan counter": lambda s: s.update(resumed_frames=float("nan")),
            "float total": lambda s: s.update(total_frames=64.0),
            "text skipped": lambda s: s["repeated_frames"].update(skipped="16"),
        }
        for name, change in changes.items():
            with self.subTest(name):
                path.write_text(original, encoding="utf-8")
                self._summary(self.with_option, change)
                self.assertIn("ERRO", self._compare_error())
        for name, content in {
            "list root": '["repeated_frames"]',
            "duplicate key": original.replace("{", '{"total_frames": 1,', 1),
            "overflow": original.replace('"resumed_frames": 0', '"resumed_frames": 1e999'),
            "deep": "[" * 100_000,
        }.items():
            with self.subTest(name):
                path.write_text(content, encoding="utf-8")
                self.assertIn("ERRO", self._compare_error())

    def test_oversized_files_are_refused_before_reading(self) -> None:
        for limit, name in (("MAX_SMALL_BYTES", "summary"), ("MAX_FILE_BYTES", "tracking")):
            with (
                self.subTest(name),
                mock.patch.object(script, limit, 10, create=True),
                self.assertRaisesRegex(ValueError, "larger than"),
            ):
                script.read_run(self.without, self.base.video, skipped=False)

    def test_summary_must_belong_to_the_tracking_file(self) -> None:
        self._summary(self.without, lambda s: s["export"].update(sha256="0" * 64))
        self.assertIn("another tracking", self._compare_error())

    def test_skipped_count_must_match_the_map(self) -> None:
        self._summary(self.with_option, lambda s: s["repeated_frames"].update(skipped=3))
        self.assertIn("skipped", self._compare_error())

    def test_a_run_without_a_map_must_have_the_video_rate(self) -> None:
        # A run that skipped frames, passed off as a normal one after losing its map.
        next(self.with_option.glob("*.frame_map.json")).unlink()
        self._summary(self.with_option, lambda s: s["repeated_frames"].update(skipped=0))
        with self.assertRaisesRegex(ValueError, "fps"):
            script.read_run(self.with_option, self.base.video, skipped=True)

    def test_unpack_refuses_loose_json(self) -> None:
        out = self.root / "refused"
        for content in (b'{"a": NaN}', b'{"a": 1e999}', b'{"a": 1, "a": 2}', b"[]", b"[" * 100_000):
            with self.subTest(content[:20]), self.assertRaises(ValueError):
                script.unpack(self._zip(extra={"comparacao.json": content}), out)
            self.assertFalse(out.exists())

    def test_corrupt_zip_data_gives_a_clean_error(self) -> None:
        archive = self._zip()
        with mock.patch.object(script.zipfile.ZipExtFile, "read", side_effect=zlib.error("bad")):
            errors = io.StringIO()
            args = ["unpack", "--archive", str(archive), "--output-dir", str(self.root / "z")]
            with contextlib.redirect_stderr(errors):
                self.assertEqual(2, script.main(args))
        self.assertIn("ERRO", errors.getvalue())

    def _zip(self, extra: dict[str, bytes] | None = None, drop: str = "") -> Path:
        (self.root / "comparacao.json").write_text("{}", encoding="utf-8")
        (self.root / "versoes.txt").write_text("torch\n", encoding="utf-8")
        files = [self.root / "comparacao.json", self.root / "versoes.txt"]
        for folder in (self.without, self.with_option):
            files += [folder / name for name in script.RUN_FILES]
        files += self.with_option.glob("*.frame_map.json")
        members = {path.relative_to(self.root).as_posix(): path.read_bytes() for path in files}
        members.pop(drop, None)
        members.update(extra or {})
        archive = self.root / "result.zip"
        with zipfile.ZipFile(archive, "w") as target:
            for name, content in members.items():
                target.writestr(name, content)
        return archive

    def test_unpack_gives_runs_that_compare(self) -> None:
        out = self.root / "out" / "new"
        args = ["unpack", "--archive", str(self._zip()), "--output-dir", str(out)]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, script.main(args))
            args = ["compare", "--video", str(self.base.video), "--no-possession"]
            args += ["--without", str(out / "sem-opcao"), "--with", str(out / "com-opcao")]
            self.assertEqual(0, script.main([*args, "--json", str(out / "again.json")]))
        self.assertIn("whole_clip", json.loads((out / "again.json").read_text(encoding="utf-8")))
        with self.assertRaisesRegex(ValueError, "already exists"):
            script.unpack(self.root / "result.zip", out)

    def test_unpack_refuses_other_contents_and_writes_nothing(self) -> None:
        out = self.root / "refused"
        cases = [
            {"extra": {"../evil.py": b"x"}},
            {"extra": {"sem-opcao/json.py": b"x"}},
            {"drop": "sem-opcao/summary.json"},
            {"extra": {"com-opcao/tracking.json.0123456789abcdef.frame_map.json": b"{}"}},
            {"extra": {"comparacao.json": b"not json"}},
            {"extra": {"com-opcao/tracking.json": b"{}"}},  # The map is of another file.
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                script.unpack(self._zip(**case), out)
            self.assertFalse(out.exists())
        self.assertFalse((self.root.parent / "evil.py").exists())

    def test_notebook_download_cell_makes_a_zip_that_unpacks(self) -> None:
        (self.root / "versoes.txt").write_text("torch\n", encoding="utf-8")
        downloaded: list[str] = []
        colab = types.ModuleType("google.colab")
        colab.files = types.SimpleNamespace(download=downloaded.append)
        google = types.ModuleType("google")
        google.colab = colab
        scope = {"ROOT": self.root, "OUTPUT": self.root, "hashlib": hashlib}
        with mock.patch.dict(sys.modules, {"google": google, "google.colab": colab}):
            exec(_code_cells()[-1], scope)
        out = self.root / "unpacked"
        script.unpack(Path(downloaded[0]), out)
        self.assertEqual(1, len(list(out.glob("com-opcao/*.frame_map.json"))))
        self.assertFalse((out / "comparacao.json").exists())


def _code_cells() -> list[str]:
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return ["".join(c["source"]) for c in cells if c["cell_type"] == "code"]


class NotebookTest(unittest.TestCase):
    def test_notebook_has_no_output_and_every_cell_compiles(self) -> None:
        text = NOTEBOOK.read_text(encoding="utf-8")
        cells = [c for c in json.loads(text)["cells"] if c["cell_type"] == "code"]
        for cell in cells:
            self.assertEqual((cell["outputs"], cell["execution_count"]), ([], None))
            compile("".join(cell["source"]), NOTEBOOK.name, "exec")
        self.assertNotIn("drive.mount", text)
        self.assertNotIn("C:\\\\Users", text)

    def test_runs_differ_only_in_the_flag_and_the_folder(self) -> None:
        commands: list[list[str]] = []
        with tempfile.TemporaryDirectory() as folder:
            scope = {
                "INPUT": Path(folder),
                "OUTPUT": Path(folder),
                "CV": ROOT,
                "sys": sys,
                "run": lambda *command, **_: commands.append([str(c) for c in command]),
            }
            with contextlib.redirect_stdout(io.StringIO()):
                exec(next(c for c in _code_cells() if "run_pipeline.py" in c), scope)
        parser = build_parser()
        without, with_option = (vars(parser.parse_args(c[3:])) for c in commands)
        differ = {key for key in without if without[key] != with_option[key]}
        self.assertEqual({"skip_repeated_frames", "work_dir", "output", "summary_json"}, differ)
        self.assertEqual("cuda:0", with_option["device"])


if __name__ == "__main__":
    unittest.main()
