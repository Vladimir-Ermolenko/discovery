from datetime import date
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock


spec = importlib.util.spec_from_file_location("check_uon_amo", Path(__file__).resolve().parents[1] / "scripts/check_uon_amo.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


DAY = date(2026, 11, 26)


def request(rid, value="", **kwargs):
    return {"id": rid, "dat": "2026-11-26 12:00", "manager_name": "Анна", "manager_surname": "Иванова",
            "extended_fields": [{"id": 208476, "value": value}], **kwargs}


class CheckTests(unittest.TestCase):
    def test_empty_field_formats_and_nonempty_id(self):
        for fields in ([], None, {}, [{"id": "208476", "value": "  "}], {"208476": "0"},
                       {"anything": {"id": 208476, "value": None}}):
            with self.subTest(fields=fields):
                self.assertTrue(check.missing_amo({"extended_fields": fields}))
        for fields in ([{"id": 208476, "value": "43506265"}], {"208476": "43506265"}):
            self.assertFalse(check.missing_amo({"extended_fields": fields}))
        self.assertFalse(check.missing_amo({"extended_fields": {"208476": {"value": "43506265"}}}))
        with self.assertRaises(RuntimeError):
            check.missing_amo({"extended_fields": "not a field collection"})

    def test_all_pages_use_refreshed_details_and_creation_date(self):
        replies = {
            "requests/2026-11-26/2026-11-26/1.json": {"requests": [{"id": 1}, {"id": 2}], "pages_all": 2},
            "requests/2026-11-26/2026-11-26/2.json": {"requests": [{"id": 3}], "pages_all": 2},
            "request/1.json": {"request": [request(1)]},
            "request/2.json": {"request": [request(2, "43506265")]},
            "request/3.json": {"request": [request(3, dat="2026-11-25 23:00")]},
        }
        client = Mock()
        client.get.side_effect = replies.__getitem__
        count, missing = check.scan(client, DAY)
        self.assertEqual(count, 3)
        self.assertEqual(missing, [{"id": "1", "number": "1", "manager": "Иванова Анна"}])

    def test_repeated_page_and_unreadable_details_fail_the_whole_check(self):
        client = Mock()
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 2}, {"request": [request(1)]},
                                 {"requests": [{"id": 1}], "pages_all": 2}]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY)
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 1}, None]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY)

    def test_no_requests_no_message(self):
        client = Mock()
        client.get.return_value = {"requests": [], "pages_all": 0}
        self.assertEqual(check.scan(client, DAY), (0, []))
        self.assertEqual(list(check.messages([], DAY)), [])

    def test_missing_second_page_fails_instead_of_sending_partial_report(self):
        client = Mock()
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 2},
                                 {"request": [request(1)]}, None]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY)

    def test_links_managers_and_html_escaping(self):
        text, ids = next(check.messages([{"id": "19", "number": "0021", "manager": "Анна <ОП>"}], DAY))
        self.assertIn('href="https://id39330.u-on.ru/request_edit.php?r_id=19"', text)
        self.assertIn("№0021", text)
        self.assertIn("Анна &lt;ОП&gt;", text)
        self.assertEqual(ids, ["19"])

    def test_retry_skips_sent_records_but_includes_new_ones(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state.json"
            send = Mock()
            rows = [{"id": "1", "number": "1", "manager": "Анна"}]
            self.assertEqual(check.deliver(rows, DAY, state, "-1001", send), 1)
            self.assertEqual(check.deliver(rows, DAY, state, "-1001", send), 0)
            rows.append({"id": "2", "number": "2", "manager": "Борис"})
            self.assertEqual(check.deliver(rows, DAY, state, "-1001", send), 1)
            self.assertEqual(send.call_count, 2)
            self.assertNotIn("r_id=1", send.call_args.args[0])

    def test_failed_delivery_does_not_record_success(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "state.json"
            send = Mock(side_effect=RuntimeError("network"))
            with self.assertRaises(RuntimeError):
                check.deliver([{"id": "1", "number": "1", "manager": "Анна"}], DAY, state, "-1001", send)
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
