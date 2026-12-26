import unittest
from unittest.mock import Mock, patch

import xbox_price


class GetCatalogIdsTests(unittest.TestCase):
    @patch("xbox_price.requests.get")
    def test_combines_sigls_and_deduplicates_product_ids(self, mock_get):
        responses = []
        for product_ids in (["FIRST", "SHARED"], ["SECOND", "SHARED"], ["THIRD"]):
            response = Mock()
            response.json.return_value = [{"id": product_id} for product_id in product_ids]
            responses.append(response)
        mock_get.side_effect = responses

        ids = xbox_price.get_catalog_ids()

        self.assertEqual(ids, ["FIRST", "SHARED", "SECOND", "THIRD"])
        self.assertEqual(mock_get.call_count, len(xbox_price.SIGL_IDS))

    @patch("xbox_price.requests.get")
    def test_single_sigl_and_limit_remain_supported(self, mock_get):
        response = Mock()
        response.json.return_value = [{"id": "FIRST"}, {"id": "SECOND"}]
        mock_get.return_value = response

        ids = xbox_price.get_catalog_ids(sigl_id="custom-sigl", limit=1)

        self.assertEqual(ids, ["FIRST"])
        self.assertEqual(mock_get.call_args.kwargs["params"]["id"], "custom-sigl")


class GetBackwardCompatibilityIdsTests(unittest.TestCase):
    @patch("xbox_price.requests.get")
    def test_reads_and_normalizes_generation_lists(self, mock_get):
        response = Mock()
        response.text = (
            'gameIdArrays["xbox360"] = ["bvmnmc4j8klh", "SECOND"];'
            'gameIdArrays["xboxOG"] = ["original"];'
        )
        mock_get.return_value = response

        ids = xbox_price.get_backward_compatibility_ids()

        self.assertEqual(
            ids,
            {
                "xbox360": ["BVMNMC4J8KLH", "SECOND"],
                "xboxOG": ["ORIGINAL"],
            },
        )
        mock_get.assert_called_once()

    @patch("xbox_price.requests.get")
    def test_raises_if_a_generation_list_is_missing(self, mock_get):
        response = Mock()
        response.text = 'gameIdArrays["xbox360"] = ["BVMNMC4J8KLH"];'
        mock_get.return_value = response

        with self.assertRaisesRegex(ValueError, "xboxOG"):
            xbox_price.get_backward_compatibility_ids()


class GetPlatformTests(unittest.TestCase):
    def test_uses_source_generation_ids_and_prioritizes_original_xbox(self):
        product = {"ProductId": "BVMNMC4J8KLH", "Properties": {}}
        self.assertEqual(
            xbox_price.get_platform(
                product,
                original_xbox_ids={"BVMNMC4J8KLH"},
                xbox360_ids={"BVMNMC4J8KLH"},
            ),
            "オリジナル Xbox",
        )
        self.assertEqual(
            xbox_price.get_platform(product, original_xbox_ids=set(), xbox360_ids={product["ProductId"]}),
            "Xbox 360",
        )


class RenderHtmlTests(unittest.TestCase):
    def test_table_headers_are_sortable_and_rows_have_sort_values(self):
        product = {
            "ProductId": "PRODUCTID123",
            "LocalizedProperties": [{"ProductTitle": "テストタイトル"}],
            "DisplaySkuAvailabilities": [
                {
                    "Availabilities": [
                        {
                            "Actions": ["Purchase"],
                            "OrderManagementData": {
                                "Price": {"ListPrice": 100, "MSRP": 200}
                            },
                            "Conditions": {"EndDate": "2026-12-31T00:00:00Z"},
                        }
                    ]
                }
            ],
        }

        html = xbox_price.render_html(
            {"オリジナル Xbox": [product], "Xbox 360": []},
            product_count=1,
        )

        self.assertEqual(html.count('class="sort-button"'), 8)
        self.assertIn('data-sort-type="number" data-sort-value="50"', html)
        self.assertIn('data-sort-value="100"', html)
        self.assertIn("new Intl.Collator", html)


if __name__ == "__main__":
    unittest.main()
