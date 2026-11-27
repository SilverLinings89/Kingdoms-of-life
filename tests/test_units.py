import unittest

from pipeline.col import parse_hit
from pipeline.llm import parse_json_object
from pipeline.textmatch import check_fact, numbers, quote_in_text
from pipeline.wiki import build_link_query, first_paragraph

ARTICLE = ("Bats are the only mammals capable of true and sustained flight. "
           "With more than 1,400 species, bats are the second largest order of mammals after rodents.")


class TextMatch(unittest.TestCase):
    def test_quote_found_despite_typography(self):
        self.assertTrue(quote_in_text("Bats are the only mammals capable of true and sustained flight", ARTICLE))
        self.assertTrue(quote_in_text("bats are  the ONLY mammals capable of true\nand sustained flight.", ARTICLE))

    def test_invented_quote_fails(self):
        self.assertFalse(quote_in_text("Bats are the only mammals that can see ultraviolet light", ARTICLE))

    def test_short_quote_fails(self):
        self.assertIn("shorter", check_fact("Bats fly.", "Bats are", ARTICLE)[0])

    def test_thousands_separator(self):
        self.assertEqual(numbers("more than 1,400 species"), {"1400"})
        self.assertEqual(numbers("1400 or 1.50"), {"1400", "1.5"})

    def test_number_not_in_quote(self):
        problems = check_fact("Chiroptera has more than 1,500 species.",
                              "With more than 1,400 species, bats are the second largest order", ARTICLE)
        self.assertEqual(problems, ["numbers not in the quote: 1500"])

    def test_good_fact_passes(self):
        self.assertEqual(check_fact("Chiroptera has more than 1,400 species.",
                                    "With more than 1,400 species, bats are the second largest order", ARTICLE), [])

    def test_ellipsis_rejected(self):
        self.assertIn("ellipsis", check_fact("Bats fly.", "Bats are the only mammals ... flight", ARTICLE)[0])


class Parsing(unittest.TestCase):
    def test_parse_search_hit(self):
        hit = {"id": "X1", "classification": [{"id": "M", "name": "Mammalia", "rank": "class"}],
               "usage": {"id": "X1", "status": "accepted",
                         "name": {"scientificName": "Chiroptera", "authorship": "Blumenbach, 1779", "rank": "order"}}}
        rec = parse_hit(hit)
        self.assertEqual((rec["name"], rec["rank"], rec["authorship"], rec["extinct"]),
                         ("Chiroptera", "order", "Blumenbach, 1779", False))

    def test_parse_json_with_fences_and_thinking(self):
        raw = '<think>hmm {"no": 1}</think>Sure:\n```json\n{"facts": []}\n```'
        self.assertEqual(parse_json_object(raw), {"facts": []})

    def test_sparql_escapes_quotes(self):
        q = build_link_query(['Odd"Name'], "order", "Q7377", "en")
        self.assertIn('"Odd\\"Name"', q)
        self.assertIn("wdt:P171+ wd:Q7377", q)
        top = build_link_query(["Fungi"], "kingdom", None, "en")
        self.assertIn("FILTER(?rank = wd:Q36732)", top)  # no anchor, so the rank is required

    def test_first_paragraph_cuts_at_sentence(self):
        lead = ("A" * 300 + ". ") * 4
        self.assertTrue(first_paragraph(lead).endswith("."))


if __name__ == "__main__":
    unittest.main()
