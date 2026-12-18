import hashlib
import tempfile
import unittest
from pathlib import Path

from src.common.config import REPO_ROOT, load_league_config
from src.common.constants import PBP_SLOT_MAP, POSITION_MAP, SLOT_MAP, resolve_player_position
from src.common.io import atomic_write, sha256_file
from src.common.protocol import redact


class TestCommonModules(unittest.TestCase):
    def test_load_league_config_reads_repo_and_falls_back_from_scratch(self) -> None:
        cfg = load_league_config(REPO_ROOT)
        self.assertEqual(cfg["defaultLeagueId"], 1669256142)
        self.assertEqual(len(cfg["checkpoints"]), 6)

        with tempfile.TemporaryDirectory() as tmp:
            fallback_cfg = load_league_config(Path(tmp))
            self.assertEqual(fallback_cfg["defaultLeagueId"], 1669256142)

    def test_slot_map_distinction_preserved(self) -> None:
        self.assertEqual(SLOT_MAP[20], "BE")
        self.assertEqual(PBP_SLOT_MAP[20], "Bench")

    def test_atomic_write_preserves_lf_and_validates_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "out.json"
            payload = '{"ok": true}\n'
            atomic_write(target, payload, validate_json=True)
            self.assertEqual(target.read_bytes(), payload.encode("utf-8"))
            self.assertEqual(
                sha256_file(target), hashlib.sha256(payload.encode("utf-8")).hexdigest()
            )

            bad_target = Path(tmp) / "bad.json"
            with self.assertRaises(ValueError):
                atomic_write(bad_target, "{invalid", validate_json=True)
            self.assertFalse(bad_target.exists())
            self.assertFalse(bad_target.with_name("bad.json.tmp").exists())

    def test_redact_masks_secrets(self) -> None:
        self.assertEqual(redact("token=abc xyz", "abc", ""), "token=[REDACTED] xyz")

    def test_position_map_and_resolve_player_position_idp(self) -> None:
        self.assertEqual(
            {k: POSITION_MAP[k] for k in (9, 10, 11, 12, 13)},
            {9: "DT", 10: "DE", 11: "LB", 12: "CB", 13: "S"},
        )
        # eligibleSlots takes precedence over defaultPositionId
        self.assertEqual(resolve_player_position(13, [13, 14, 15, 20, 21]), "S")
        self.assertEqual(resolve_player_position(12, [12, 14, 15]), "CB")
        self.assertEqual(resolve_player_position(11, [10, 15]), "LB")
        self.assertEqual(resolve_player_position(10, [9, 11, 15]), "DE")
        self.assertEqual(resolve_player_position(9, [8, 11, 15]), "DT")
        # Fallback to POSITION_MAP when eligibleSlots is absent
        self.assertEqual(resolve_player_position(13, None), "S")
        self.assertEqual(resolve_player_position(True, None, fallback="QB"), "QB")


if __name__ == "__main__":
    unittest.main()
