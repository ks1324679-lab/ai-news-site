import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_news
import summarize
import main
import generate_site
from news_utils import jst_date, sort_articles, safe_url


def article(index, published="2027-01-01T10:00:00+00:00"):
    return {"id": str(index), "title": f"News {index}", "url": f"https://example.com/{index}",
            "source": "Example", "language": "en", "summary_original": "Source excerpt",
            "published": published, "thumbnail": ""}


def result(index):
    return {"index": index, "title_ja": f"ニュース {index}", "summary_ja": "新しい技術を発表しました。",
            "category": "研究・論文"}


def response(results):
    return SimpleNamespace(text=json.dumps(results, ensure_ascii=False))


class HttpError(Exception):
    def __init__(self, code):
        self.code = code


class SummaryTests(unittest.TestCase):
    def test_validation_uses_explicit_indexes_and_accepts_fences(self):
        batch = [article(1), article(2)]
        results = [result(2), result(1)]
        normalized = summarize.validate_response(" ```json\n" + json.dumps(results) + "\n``` ", batch)
        self.assertEqual([x["title_ja"] for x in normalized], ["ニュース 1", "ニュース 2"])

    def test_rejects_invalid_batch_without_partial_assignment(self):
        cases = [
            [result(1)], [result(1), result(1)],
            [result(1), {**result(2), "index": 3}],
            [result(1), {**result(2), "index": True}],
            [result(1), {**result(2), "index": "2"}],
            [result(1), {k: v for k, v in result(2).items() if k != "index"}],
            [result(1), {**result(2), "summary_ja": "English only"}],
            [result(1), {**result(2), "title_ja": "English only"}],
            [result(1), {**result(2), "category": "unknown"}],
            [result(1), {**result(2), "summary_ja": " "}],
            {"items": [result(1), result(2)]},
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(summarize.InvalidSummary):
                summarize.validate_response(json.dumps(case), [article(1), article(2)])
        with self.assertRaises(summarize.InvalidSummary):
            summarize.validate_response("not JSON", [article(1)])

    def run_mock(self, inputs, outcomes):
        model = Mock()
        model.generate_content.side_effect = outcomes
        with patch.object(summarize, "create_client", return_value=SimpleNamespace(models=model)), \
             patch.object(summarize, "log_line"), patch.object(summarize.time, "sleep") as sleep:
            output = summarize.summarize_articles(inputs)
        return output, model.generate_content.call_count, sleep

    def test_transient_503_then_valid(self):
        original = [article(1)]
        out, calls, sleep = self.run_mock(original, [HttpError(503), response([result(1)])])
        self.assertEqual(calls, 2)
        sleep.assert_called_once_with(5)
        self.assertEqual(out[0]["summary_status"], "ok")
        self.assertNotIn("title_ja", original[0])

    def test_invalid_batch_then_retry(self):
        out, calls, _ = self.run_mock([article(1), article(2)], [
            response([result(1), result(1)]), response([result(1), result(2)])])
        self.assertEqual(calls, 2)
        self.assertEqual(out[1]["title_ja"], "ニュース 2")

    def test_exhausted_batch_then_other_batch_succeeds(self):
        inputs = [article(n) for n in range(1, 7)]
        out, calls, _ = self.run_mock(inputs, [HttpError(503), HttpError(503), HttpError(503),
                                                 response([result(1)])])
        self.assertEqual(calls, 4)
        self.assertEqual([x["id"] for x in out], [x["id"] for x in inputs])
        self.assertEqual([x["summary_status"] for x in out], ["fallback"] * 5 + ["ok"])
        self.assertEqual(out[4]["title_ja"], inputs[4]["title"])
        with tempfile.TemporaryDirectory() as td, patch.object(summarize, "DATA_DIR", Path(td)):
            data = json.loads(summarize.save_summarized_articles(out, "2027-01-01").read_text())
            self.assertEqual(data["fallback_count"], 5)
            self.assertEqual(data["articles"][0]["summary_status"], "fallback")

    def test_entire_batch_failure_aborts(self):
        with self.assertRaises(RuntimeError):
            self.run_mock([article(1)], [HttpError(503), HttpError(503), HttpError(503)])

    def test_missing_key_aborts(self):
        with patch.object(summarize, "create_client", return_value=None):
            with self.assertRaises(RuntimeError):
                summarize.summarize_articles([article(1)])

    def test_missing_model_does_not_loop(self):
        model = Mock()
        model.generate_content.side_effect = HttpError(404)
        with patch.object(summarize, "create_client", return_value=SimpleNamespace(models=model)), \
             patch.object(summarize, "log_line"), self.assertRaises(RuntimeError):
            summarize.summarize_articles([article(1)])
        model.generate_content.assert_called_once()


class CollectionTests(unittest.TestCase):
    def test_sort_instant_before_cap_and_deduplicate(self):
        older = article(1, "2027-01-01T23:00:00+09:00")
        newer = article(2, "2027-01-01T19:38:00+00:00")
        duplicate = {**newer, "title": "Alternate title"}
        with patch.object(fetch_news, "RSS_FEEDS", [{"name": "fixture"}]), \
             patch.object(fetch_news, "fetch_feed", return_value=[older, newer, duplicate]), \
             patch.object(fetch_news, "MAX_TOTAL_ARTICLES", 1):
            self.assertEqual(fetch_news.fetch_all_news(), [newer])
        self.assertEqual(sort_articles([older, newer]), [newer, older])
        self.assertEqual(jst_date(newer["published"]), "2027-01-02")

    def test_zero_results_fail_without_publication(self):
        with patch.object(main, "fetch_all_news", return_value=[]), \
             patch.object(main, "save_raw_articles") as raw, \
             patch.object(main, "save_summarized_articles") as save, \
             patch.object(main, "generate_site") as render, self.assertRaises(RuntimeError):
            main.main()
        raw.assert_not_called()
        save.assert_not_called()
        render.assert_not_called()

    def test_all_summary_failures_do_not_publish(self):
        with patch.object(main, "fetch_all_news", return_value=[article(1)]), \
             patch.object(main, "save_raw_articles"), \
             patch.object(main, "summarize_articles", side_effect=RuntimeError("all failed")), \
             patch.object(main, "save_summarized_articles") as save, \
             patch.object(main, "generate_site") as render, self.assertRaises(RuntimeError):
            main.main()
        save.assert_not_called()
        render.assert_not_called()


class SiteTests(unittest.TestCase):
    def test_render_sort_jst_warning_and_escape(self):
        with tempfile.TemporaryDirectory() as td:
            docs = Path(td)
            data_dir = docs / "data"
            data_dir.mkdir()
            items = [
                {**article(1, "2027-01-01T23:00:00+09:00"), "category": "その他", "summary": "normal"},
                {**article(2, "2027-01-01T19:38:00+00:00"), "category": "その他",
                 "summary": '<img src=x onerror=alert(1)>', "title": '<script>alert(1)</script>',
                 "url": "javascript:alert(1)", "summary_status": "fallback"},
            ]
            file = data_dir / "news_2027-01-01.json"
            fixture = json.dumps({"date": "2027-01-01", "generated_at": "2027-01-01T01:00:00Z",
                                  "count": 2, "articles": items})
            file.write_text(fixture)
            with patch.object(generate_site, "DOCS_DIR", docs), patch.object(generate_site, "DATA_DIR", data_dir):
                generate_site.generate_site()
            html = (docs / "index.html").read_text()
            self.assertLess(html.index('id="card-2"'), html.index('id="card-1"'))
            self.assertIn("2027-01-02</time>", html)
            self.assertIn("日本語要約未取得", html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
            self.assertNotIn('href="javascript:', html)
            self.assertEqual(file.read_text(), fixture)
            self.assertEqual(safe_url("javascript:alert(1)"), "")


if __name__ == "__main__":
    unittest.main()
