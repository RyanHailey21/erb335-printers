"""Offline fixtures. Never connect to a printer."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parent / "skills/erb335-printers/scripts"))
import ender
import printer_cli

FILE = b"""; printer_model = ENDER3S1PRO
; nozzle_diameter = 0.4
; first_layer_height = 0.24
; filament_type = PETG
G90
M83
G28
M420 S1 Z10
M104 S240
M140 S75
G1 Z.24
G1 X10 Y10
G1 X20 E1
G1 X24
G1 Z.64
G1 Y30
G1 Z.24
G1 X28 E1
M104 S0
M140 S0
"""


class Inspect(unittest.TestCase):
    def test_travel(self):
        r = ender.preflight(FILE, "PETG")
        self.assertEqual((r["low_travel_mm"], r["raised_travel_mm"]), (4, 20))
        self.assertEqual(r["first_targets_c"], {"bed": 75, "tool": 240})
        with self.assertRaises(ValueError):
            ender.preflight(FILE, "PLA")

    def test_reject(self):
        for original, change in [
            (b"M420 S1 Z10", b"; M420 S1 Z10"),
            (b"M420 S1 Z10", b"M420 S1 Z10\nG28"),
            (b"X24", b"X226"),
            (b"X24", b"X226 X24"),
            (b"G1 X24", b"N333 G1 X226"),
            (b"X24", b"X-1"),
            (b"X24", b"Z-0.1"),
            (b"G1 X24", b"G91"),
            (b"M104 S0", b""),
            (b"M83", b"M82"),
            (b"ENDER3S1PRO", b"K2"),
            (b"0.4\n;", b"0.6\n;"),
            (b"G1 X24", b"M851 Z-2.15"),
            (b"G1 X24", b"G2 X20 Y10 I-15 J0 E.5"),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                ender.preflight(FILE.replace(original, change))

    def test_slice_estimates(self):
        for stat in (b"used [g] = ", b"weight [g] : "):
            data = (
                FILE
                + b"; total filament "
                + stat
                + b"133.24\n; estimated printing time (normal mode) = 16h 55m 29s\n"
            )
            report = ender.preflight(data)
            self.assertEqual(report["filament_g"], 133.24)
            self.assertEqual(report["estimate"], "16h 55m 29s")

    def test_mesh(self):
        raw = "Send: M503\nM420 S1 Z10\nM851 X-40 Y-40 Z-2\n" + "\n".join(
            f"G29 W I{x} J{y} Z-0.15" for x in range(4) for y in range(4)
        )
        with self.assertRaises(ValueError):
            ender.mesh_report(raw + "\nSend: M503\n")
        a = dict(ender.mesh_report(raw), printer="steve")
        b = dict(ender.mesh_report(raw.replace("-0.15", "0.05")), printer="steve")
        self.assertEqual(ender.compare(b, a)["mean_mm"], 0.2)
        with self.assertRaises(ValueError):
            ender.compare(b, dict(a, printer="kate"))

    def test_json_cli(self):
        with (
            patch.object(
                sys,
                "argv",
                [
                    "cli",
                    "upload",
                    "steve",
                    "missing.gcode",
                    "--print",
                    "--sha256",
                    "0" * 64,
                ],
            ),
            patch.object(Path, "is_file", return_value=True),
            patch.object(Path, "read_bytes", return_value=FILE),
            patch.object(printer_cli, "OctoPrintClient") as client,
        ):
            self.assertNotEqual(printer_cli.main(), 0)
            client.assert_not_called()


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.ready = {"state": {"text": "Operational", "flags": {"ready": True}}}
        self.file = {
            "name": "plate.gcode",
            "path": "plate.gcode",
            "size": len(FILE),
            "origin": "local",
        }
        self.client.upload_gcode.return_value = {"files": {"local": self.file}}

    def start(self):
        ender.start_checked(self.client, Path("plate.gcode"), FILE)

    def test_busy(self):
        self.ready["state"]["flags"]["paused"] = True
        self.client.request.return_value = self.ready
        with self.assertRaises(ValueError):
            self.start()
        self.client.upload_gcode.assert_not_called()

    def test_timeout(self):
        self.client.request.return_value = self.ready
        self.client.upload_gcode.side_effect = TimeoutError()
        with self.assertRaisesRegex(RuntimeError, "Do not resend"):
            self.start()
        self.client.upload_gcode.assert_called_once()

    @patch("ender.time.sleep")
    def test_pending_then_match(self, _):
        self.client.request.side_effect = [
            self.ready,
            {"state": "Starting", "job": {"file": {}}},
            {"state": "Printing", "job": {"file": self.file}},
        ]
        self.start()
        self.client.upload_gcode.assert_called_once_with(
            Path("plate.gcode"), start_print=True, data=FILE
        )

    @patch("ender.time.sleep")
    def test_wrong_active_job(self, _):
        for fields in [
            {"size": 1},
            {"path": "other"},
            {"origin": "sdcard"},
            {"name": "other"},
        ]:
            self.client.request.side_effect = [
                self.ready,
                {"state": "Printing", "job": {"file": dict(self.file, **fields)}},
            ]
            with self.assertRaises(RuntimeError):
                self.start()
            self.client.upload_gcode.assert_called_once()
            self.client.reset_mock()


if __name__ == "__main__":
    unittest.main()
