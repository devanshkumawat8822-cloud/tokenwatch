import unittest
import tokenwatch


class TestTokenwatch(unittest.TestCase):
    def test_cost_calculation(self):
        prices = {"claude-sonnet-4": {"in": 3.0, "out": 15.0, "cache_write": 3.75, "cache_read": 0.30}}
        cost = tokenwatch.calc_cost_usd(
            model="claude-sonnet-4-20250514",
            input_tokens=1_000_000,
            output_tokens=100_000,
            cache_write=0,
            cache_read=0,
            prices=prices,
        )
        self.assertAlmostEqual(cost, 4.5, places=4)

    def test_local_ollama_is_free(self):
        prices = tokenwatch.DEFAULT_PRICES
        self.assertEqual(tokenwatch.calc_cost_usd("ollama/qwen2.5-coder", 50000, 10000, 0, 0, prices), 0.0)
        self.assertEqual(tokenwatch.calc_cost_usd("phi4", 50000, 10000, 0, 0, prices, is_local=True), 0.0)

    def test_paid_llama_not_marked_free(self):
        prices = tokenwatch.DEFAULT_PRICES
        cost = tokenwatch.calc_cost_usd("meta-llama/llama-3.3-70b-instruct", 1_000_000, 0, 0, 0, prices)
        self.assertGreater(cost, 0.0)

    def test_is_local_url(self):
        self.assertTrue(tokenwatch.is_local_url("http://localhost:11434"))
        self.assertTrue(tokenwatch.is_local_url("http://127.0.0.1:8787/v1"))
        self.assertFalse(tokenwatch.is_local_url("https://api.openai.com"))

    def test_currency_formatting_and_conversion(self):
        cfg = {"currency": "INR", "usd_to_inr": 86.0}
        self.assertEqual(tokenwatch.fmt_money(2.0, cfg), "₹172.00")
        self.assertAlmostEqual(tokenwatch.to_usd(172.0, "INR", 86.0, 2.0), 2.0, places=4)

    def test_match_price_default(self):
        p = tokenwatch.match_price("some-brand-new-model", tokenwatch.DEFAULT_PRICES)
        self.assertEqual(p, tokenwatch.DEFAULT_PRICES["default"])


if __name__ == "__main__":
    unittest.main()