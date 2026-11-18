import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch


def hotel(name="Mala Hotel", adults="2", children="0", price="143533", currency="RUB"):
    return {
        "hotelname": name, "hotelstars": "2", "hotelcode": "10",
        "hotelregionname": "Пхукет", "flydate": "12.12.2026",
        "nights": "8", "adults": adults, "child": children,
        "price": price, "currency": currency, "countryname": "Таиланд",
        "departurename": "Новосибирск", "meal": "BB",
    }


class QuoteTests(unittest.TestCase):
    def setUp(self):
        from tourvisor import quiquo
        self.qq = quiquo

    def test_four_search_ids_including_two_star_pass_through(self):
        keys = ["expensive", "cheap", "fourth", "middle"]
        values = {
            "expensive": hotel("Hotel A", price="200000"),
            "cheap": hotel("Hotel B", price="140001"),
            "middle": hotel("Hotel C", price="150000"),
            "fourth": hotel("Hotel D", price="160000"),
        }
        tourvisor = Mock()
        tourvisor.call.side_effect = lambda endpoint, **query: (
            {"data": {"tour": values.get(query["tourid"])}} if endpoint == "actualize.php" else {}
        )
        client = Mock()
        client.create.return_value = "https://qui-quo.ru/AB12-CD34"
        result = self.qq.make_selection(tourvisor, client, keys, {"10"}, {})
        args = client.create.call_args.args
        self.assertEqual(result.hotels, ["Hotel B", "Hotel C", "Hotel D", "Hotel A"])
        self.assertEqual([entry["price"] for entry in args[0]], [70001, 75000, 80000, 100000])
        self.assertTrue(all(entry["name"].endswith("2*") for entry in args[0]))
        self.assertTrue(all("Discovery рекомендует" in entry["comment"] for entry in args[0]))
        self.assertEqual({call.kwargs["tourid"] for call in tourvisor.call.call_args_list if
                          call.args[0] == "actualize.php"}, set(keys))
        self.assertIn("при двухместном проживании", args[1])
        self.assertIn("DISCOVERYNSK", args[2])

    def test_family_label_matches_total_and_original_currency(self):
        tourvisor = Mock()
        tourvisor.call.side_effect = lambda path, **query: (
            {"data": {"tour": hotel(children="1", currency="KZT")}} if path=="actualize.php" else {}
        )
        client = Mock()
        client.create.return_value = "https://qui-quo.ru/AB12-CD34"
        self.qq.make_selection(tourvisor, client, ["family"], set(), {"child_age_1":"8"})
        cards, heading, _ = client.create.call_args.args
        self.assertEqual((cards[0]["price"],cards[0]["currency"],cards[0]["child_ages"]), (143533,"KZT","8"))
        self.assertIn("за всех туристов", heading)

    def test_empty_or_stale_tours_do_not_create_quote(self):
        client = Mock()
        tourvisor = Mock()
        tourvisor.call.return_value = {}
        for ids in ([], ["stale"]):
            with self.assertRaises(self.qq.QuiQuoError):
                self.qq.make_selection(tourvisor, client, ids, set(), {})
        client.create.assert_not_called()

    def test_partial_actualization_never_replaces_the_original_selection(self):
        tourvisor = Mock()
        tourvisor.call.side_effect = lambda path, **query: (
            {"data": {"tour": hotel()}} if path == "actualize.php" and query["tourid"] == "valid" else {}
        )
        client = Mock()
        with self.assertRaises(self.qq.QuiQuoError):
            self.qq.make_selection(tourvisor, client, ["valid", "missing"], set(), {})
        client.create.assert_not_called()

    def test_missing_or_mismatched_party_never_gets_couple_pricing(self):
        tourvisor = Mock()
        client = Mock()
        info = hotel()
        del info["child"]
        tourvisor.call.return_value = {"data":{"tour":info}}
        with self.assertRaises(self.qq.QuiQuoError):
            self.qq.make_selection(tourvisor, client, ["valid"], set(), {"adults": "2", "child":"1"})
        client.create.assert_not_called()

    def test_disabled_preserves_old_path(self):
        tourvisor = Mock()
        with patch.object(self.qq, "settings", return_value=None):
            self.assertIsNone(asyncio.run(self.qq.publish(tourvisor, ["42"], ["Hotel"], "results", {}, "prefix\n")))
        tourvisor.call.assert_not_called()

    def test_success_is_one_link_and_keeps_prefix(self):
        outcome = self.qq.Selection("https://qui-quo.ru/AB12-CD34", ["Fresh"])
        with patch.object(self.qq, "settings", return_value={}), patch.object(self.qq,"from_settings",return_value=outcome):
            reply = asyncio.run(self.qq.publish(Mock(), ["42"], ["Old"], "old results", {}, "prefix\n"))
        self.assertEqual(reply.hotels, ["Fresh"])
        self.assertEqual(reply.url, outcome.url)
        self.assertTrue(reply.text.startswith("prefix\n"))
        self.assertEqual(reply.text.count("https://"), 1)
        self.assertNotIn("old results",reply.text)

    def test_quiquo_failure_reuses_exact_ids_in_tourvisor(self):
        manager = Mock()
        manager.get_selection_link_api = AsyncMock(return_value="https://dscv.ru/#tvcartid=123")
        active_session = object()
        with patch.object(self.qq, "settings", return_value={}), patch.object(
            self.qq, "from_settings", side_effect=self.qq.QuiQuoError("bad response")
        ) as create:
            reply = asyncio.run(self.qq.publish(manager, ["42", "43"], ["Old"], "old results", {},
                                               "prefix\n", session=active_session))
        self.assertEqual(reply.hotels, ["Old"])
        self.assertEqual(reply.url, "https://dscv.ru/#tvcartid=123")
        self.assertNotIn("old results", reply.text)
        manager.get_selection_link_api.assert_awaited_once_with(active_session, ["42", "43"], require_exact=True)
        self.assertEqual(create.call_count, 1)

    def test_two_failed_providers_return_original_offers_as_text(self):
        manager = Mock()
        manager.get_selection_link_api = AsyncMock(side_effect=RuntimeError("cart failed"))
        with patch.object(self.qq, "settings", return_value={}), patch.object(
            self.qq, "from_settings", side_effect=self.qq.QuiQuoError("bad response")
        ):
            reply = asyncio.run(self.qq.publish(manager, ["42"], ["Old"], "old results", {}, "prefix\n", session=object()))
        self.assertEqual(reply.hotels, ["Old"])
        self.assertIsNone(reply.url)
        self.assertIn("old results", reply.text)

    def test_brand_settings_are_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            local = Path(d) / ".env"
            self.assertIsNone(self.qq.settings(local))
            local.write_text("UNRELATED=present\nNADEZHDA_QUOTE_PROVIDER=quiquo\n")
            self.assertEqual(self.qq.settings(local)["NADEZHDA_QUOTE_PROVIDER"],"quiquo")


if __name__=="__main__":
    unittest.main()
