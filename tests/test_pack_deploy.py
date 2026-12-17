import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from src.deploy import pack as pd_mod


def _seed_minimal_site(root: Path, week: int = 14) -> Path:
    site = root / "preview-fusion"
    (site / "assets").mkdir(parents=True)
    (site / "data").mkdir(parents=True)
    for rel in pd_mod.FILES:
        if rel == "周报长图.png":
            (site / rel).write_bytes(b"\x89PNG\r\n\x1a\n")
        elif rel == "favicon.ico":
            (site / rel).write_bytes(b"\x00\x00\x01\x00\x01\x00")
        else:
            (site / rel).write_text("/* ok */\n", encoding="utf-8")
    (site / "assets" / "logo.txt").write_text("logo", encoding="utf-8")
    (site / "data" / "league.json").write_text(json.dumps({"week": week}), encoding="utf-8")
    return site


class TestPackDeploy(unittest.TestCase):
    def test_default_out_path_reads_week_from_league_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_minimal_site(root, week=15)
            out_path = pd_mod.default_out_path(root, site)
            self.assertEqual(out_path.parent, root)
            self.assertIn("JFFL_W15_腾讯云部署包_", out_path.name)
            self.assertTrue(out_path.name.endswith(".zip"))

    def test_pack_deploy_success_and_crc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed_minimal_site(root, week=14)
            out_zip = root / "deploy.zip"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                pd_mod.main(["--root", str(root), "--out", str(out_zip)])

            first_line = buf.getvalue().splitlines()[0]
            summary = json.loads(first_line)
            self.assertTrue(summary["crc_ok"])
            self.assertEqual(summary["out"], "deploy.zip")
            self.assertTrue(out_zip.is_file())
            with zipfile.ZipFile(out_zip) as zf:
                self.assertIsNone(zf.testzip())
                self.assertIn("index.html", zf.namelist())
                self.assertIn("favicon.ico", zf.namelist())
                self.assertIn("manifest.json", zf.namelist())
                self.assertIn("pwa.js", zf.namelist())
                self.assertIn("sw.js", zf.namelist())
                self.assertIn("data/league.json", zf.namelist())

    def test_pack_deploy_fails_on_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_minimal_site(root)
            (site / "build-info.json").unlink()
            out_zip = root / "deploy.zip"
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pd_mod.main(["--root", str(root), "--out", str(out_zip)])
            self.assertEqual(cm.exception.code, 1)
            self.assertFalse(out_zip.exists())

    def test_pack_deploy_blocks_credential_leak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = _seed_minimal_site(root)
            (site / "app.js").write_text("const leak = 'espn_s2';\n", encoding="utf-8")
            out_zip = root / "deploy.zip"
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pd_mod.main(["--root", str(root), "--out", str(out_zip)])
            self.assertEqual(cm.exception.code, 2)
            self.assertFalse(out_zip.exists())

    def test_pack_deploy_supports_built_dist_and_excludes_cjs_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            (dist / "bundles").mkdir(parents=True)
            (dist / "data").mkdir(parents=True)
            (dist / "assets").mkdir(parents=True)
            (dist / "_build-history").mkdir(parents=True)
            (dist / "index.html").write_text("<html></html>", encoding="utf-8")
            (dist / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")
            (dist / "manifest.json").write_text("{}", encoding="utf-8")
            (dist / "sw.js").write_text("/* sw */", encoding="utf-8")
            (dist / "周报长图.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (dist / "data" / "league.json").write_text(json.dumps({"week": 16}), encoding="utf-8")
            (dist / "bundles" / "main-abc123.js").write_text("console.log(1);", encoding="utf-8")
            (dist / "bundles" / "main-def456.css").write_text("body{}", encoding="utf-8")
            (dist / "build-long.cjs").write_text("// should not ship", encoding="utf-8")
            (dist / "_build-history" / "old.json").write_text("{}", encoding="utf-8")
            (dist / ".DS_Store").write_bytes(b"\x00")

            out_zip = root / "dist-deploy.zip"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                pd_mod.main(["--root", str(root), "--site-dir", "dist", "--out", str(out_zip)])

            with zipfile.ZipFile(out_zip) as zf:
                names = set(zf.namelist())
                self.assertIn("index.html", names)
                self.assertIn("bundles/main-abc123.js", names)
                self.assertIn("bundles/main-def456.css", names)
                self.assertIn("data/league.json", names)
                self.assertNotIn("build-long.cjs", names)
                self.assertNotIn("_build-history/old.json", names)
                self.assertNotIn(".DS_Store", names)


if __name__ == "__main__":
    unittest.main()
