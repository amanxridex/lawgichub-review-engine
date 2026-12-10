import unittest
from unittest.mock import patch

from trial_kit import run_case


def _send_large_sheet(file, sender):
    with sender:
        sender.send(("ok", {"file_id": file["file_id"], "text": "x" * 1_000_000}))


class TestTrialRunner(unittest.TestCase):
    def test_parent_reads_before_joining_worker(self):
        with patch.object(run_case, "_call_read", _send_large_sheet), patch.object(run_case, "LIMIT", 5):
            status, sheet = run_case._read_with_timeout({"file_id": "T_LARGE"})
        self.assertEqual(status, "ok")
        self.assertEqual(sheet["file_id"], "T_LARGE")
        self.assertEqual(len(sheet["text"]), 1_000_000)
