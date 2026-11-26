from datetime import date
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError


spec = importlib.util.spec_from_file_location("check_uon_amo", Path(__file__).resolve().parents[1] / "scripts/check_uon_amo.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


DAY = date(2026, 11, 26)
MANAGERS = {"30435", "3"}


def request(rid, value="", **kwargs):
    return {"id": rid, "dat": "2026-11-26 12:00", "manager_id": 30435,
            "manager_name": "Анна", "manager_surname": "Иванова",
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
        count, missing = check.scan(client, DAY, MANAGERS)
        self.assertEqual(count, 3)
        self.assertEqual(missing, [{"id": "1", "number": "1", "manager": "Иванова Анна"}])

    def test_scope_uses_current_owner_and_excludes_other_freelancers(self):
        replies = {
            "requests/2026-11-26/2026-11-26/1.json": {
                "requests": [{"id": 1, "manager_id": 13578}, {"id": 2},
                             {"id": 3, "manager_id": 30435}, {"id": 4}, {"id": 5}], "pages_all": 1},
            "request/1.json": {"request": [request(1, manager_id="30435")]},
            "request/2.json": {"request": [request(2, manager_id=3, manager_name="Екатерина",
                                                  manager_surname="Невская")]},
            "request/3.json": {"request": [request(3, manager_id=13578)]},
            "request/4.json": {"request": [request(4, manager_id=99999)]},
            "request/5.json": {"request": [request(5, manager_id=0)]},
        }
        client = Mock()
        client.get.side_effect = replies.__getitem__
        count, missing = check.scan(client, DAY, MANAGERS)
        self.assertEqual(count, 5)
        self.assertEqual([r["id"] for r in missing], ["1", "2"])
        self.assertEqual(missing[1]["manager"], "Невская Екатерина")

    def test_missing_or_invalid_scope_fails_before_network_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = Path(temporary) / "uon.env"
            for scope in ("", "0", "30435,all"):
                env.write_text("UON_API_KEY=test\nUON_AMO_MANAGER_IDS=" + scope + "\n")
                with self.subTest(scope=scope), patch.object(check, "Uon") as client:
                    self.assertEqual(check.main(["--env", str(env), "--send"]), 1)
                    client.assert_not_called()

    def test_repeated_page_and_unreadable_details_fail_the_whole_check(self):
        client = Mock()
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 2}, {"request": [request(1)]},
                                 {"requests": [{"id": 1}], "pages_all": 2}]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY, MANAGERS)
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 1}, None]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY, MANAGERS)

    def test_no_requests_no_message(self):
        client = Mock()
        client.get.return_value = {"requests": [], "pages_all": 0}
        self.assertEqual(check.scan(client, DAY, MANAGERS), (0, []))
        self.assertEqual(list(check.messages([], DAY)), [])

    def test_missing_second_page_fails_instead_of_sending_partial_report(self):
        client = Mock()
        client.get.side_effect = [{"requests": [{"id": 1}], "pages_all": 2},
                                 {"request": [request(1)]}, None]
        with self.assertRaises(RuntimeError):
            check.scan(client, DAY, MANAGERS)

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

    def test_telegram_gateway_accepts_identified_client_and_confirms_delivery(self):
        def gateway(req, timeout):
            # Рабочий шлюз отвечает HTTP 403/1010 стандартному Python-urllib.
            if not req.get_header("User-agent"):
                raise HTTPError(req.full_url, 403, "Forbidden", {}, None)
            self.assertEqual(req.get_header("User-agent"), "Discovery-UON-Check/1.0")
            self.assertEqual(json.loads(req.data)["chat_id"], "-1001")
            return io.StringIO('{"ok": true, "result": {"message_id": 99}}')

        target, send = check.telegram({"TELEGRAM_ALERT_CHAT_ID": -1001,
                                       "TELEGRAM_ALERT_BOT_TOKEN": "test-token",
                                       "WORKER_URL": "https://gateway.example/"})
        self.assertEqual(target, "-1001")
        with patch.object(check, "urlopen", side_effect=gateway):
            send("Проверка")


if __name__ == "__main__":
    unittest.main()
