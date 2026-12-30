# -*- coding: utf-8 -*-
"""自动化测试：用自带 60×40 mm 测试小板验证 Gerber + PnP + BOM + 原理图 + 实物照片完整流程。"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_viewer  # noqa: E402
import make_sample_board  # noqa: E402


class TestSampleBoardBuild(unittest.TestCase):
    def test_gerber_pnp_bom_sch_photo_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            zpath, pnp_path, bom_path, sch_path, photo_path = make_sample_board.make_sample(tdir / "board")
            out_html = tdir / "out_sample.html"

            class Args:
                altium_pdf = None
                gerber = str(zpath)
                pnp = str(pnp_path)
                bom = [str(bom_path)]
                sch_pdf = str(sch_path)
                photo_pdf = str(photo_path)
                photo_top = None
                photo_bottom = None
                netlist = str(tdir / "board" / "sample_netlist.csv")
                output = str(out_html)
                title = "Sample 60x40 Board"
                theme = "green"
                lang = "zh"
                px_per_mm = 20.0

            summary = build_viewer.build(Args, log=lambda *_: None)
            self.assertEqual(summary["components"], 10)
            self.assertEqual(summary["withPads"], 10)
            self.assertEqual(summary["withBom"], 10)
            self.assertEqual(summary["schItems"], 10)
            self.assertEqual(set(summary["photoSides"]), {"top", "bottom"})
            self.assertIn("inner1", summary["layers"])
            self.assertIn("inner2", summary["layers"])
            self.assertGreater(summary["nets"], 0)
            self.assertGreaterEqual(summary["namedNets"], 2)
            self.assertGreaterEqual(summary["powerNets"], 2)

            html = out_html.read_text(encoding="utf-8")
            self.assertNotIn("/*__DATA__*/null", html)
            self.assertNotIn("__TITLE__", html)
            self.assertIn("toggleSoloLayer", html)
            self.assertIn("pwrChips", html)
            self.assertIn("VCC_3V3", html)
            self.assertIn("GND", html)

            m = re.search(r"const D = (\{.*?\});", html)
            self.assertIsNotNone(m)
            data = json.loads(m.group(1))
            by_ref = {c["ref"]: c for c in data["components"]}
            # 验证 U1 通过内层1过孔连到底层 U2
            u1_nets = {p.get("net") for p in by_ref["U1"]["pads"] if p.get("net")}
            u2_nets = {p.get("net") for p in by_ref["U2"]["pads"] if p.get("net")}
            shared = u1_nets & u2_nets
            self.assertTrue(shared, "Expected cross-layer net connecting U1 and U2 via inner1")
            net_info = data["nets"]["nets"][str(next(iter(shared)))]
            self.assertIn("inner1", net_info["layers"])

            self.assertEqual(set(by_ref), {"U1", "R1", "R2", "C1", "C2", "LED1", "J1", "U2", "R3", "C3"})
            self.assertEqual(len(by_ref["U1"]["pads"]), 17)
            self.assertEqual(len(by_ref["U2"]["pads"]), 8)
            self.assertEqual(by_ref["J1"]["side"], "THT")
            self.assertEqual(len(by_ref["J1"]["pads"]), 4)
            for ref in ("U2", "R3", "C3"):
                self.assertEqual(by_ref[ref]["side"], "B")
            for ref in ("U1", "R1", "R2", "C1", "C2", "LED1"):
                self.assertEqual(by_ref[ref]["side"], "T")
            self.assertEqual(len(data["schematic"]["pages"]), 2)
            self.assertEqual(data["photo"]["top"]["corners"], [[100, 80], [701, 80], [701, 481], [100, 481]])


if __name__ == "__main__":
    unittest.main()
