import unittest

from fastapi.testclient import TestClient

from app.evidence import (
    EvidenceCategory,
    ResearchSource,
    are_same_organization,
    assess_source_metadata,
    canonicalize_url,
    categorize_source,
    detect_claim_corroboration,
    evaluate_evidence,
    extract_metric_propositions,
    find_matching_metrics,
    identify_research_gaps,
    is_syndicated_or_duplicate,
    normalize_domain,
)
from app.main import app


class EvidencePipelineTests(unittest.TestCase):
    def test_domain_normalization_preserves_valid_domains(self):
        # Regression tests for domains starting with 'w'
        self.assertEqual(normalize_domain("https://wsj.com/article", None), "wsj.com")
        self.assertEqual(normalize_domain("https://wired.com/tech", None), "wired.com")
        self.assertEqual(normalize_domain("https://walmart.com/item", None), "walmart.com")
        self.assertEqual(normalize_domain("https://www.example.com", None), "example.com")
        self.assertEqual(normalize_domain("https://example.org:8080/path", None), "example.org")
        self.assertIsNone(normalize_domain("invalid-url", "invalid"))

    def test_subdomain_organization_grouping(self):
        self.assertTrue(are_same_organization("blog.example.com", "news.example.com"))
        self.assertTrue(are_same_organization("blog.example.com", "example.com"))
        self.assertTrue(are_same_organization("example.com", "app.example.com"))
        self.assertFalse(are_same_organization("techcrunch.com", "venturebeat.com"))
        self.assertFalse(are_same_organization("reuters.com", "bloomberg.com"))

    def test_url_canonicalization_and_deduplication(self):
        url1 = "https://example.com/ai-report/"
        url2 = "https://example.com/ai-report?utm_source=twitter&utm_medium=social&ref=feed"
        self.assertEqual(canonicalize_url(url1), canonicalize_url(url2))

        url3 = "https://example.com/ai-report/part2"
        self.assertNotEqual(canonicalize_url(url1), canonicalize_url(url3))

    def test_category_word_boundary_matching_prevents_false_positives(self):
        # 'rival' should not match 'arrival'
        s_arrival = ResearchSource(
            id="s1",
            title="The Arrival of Spring in California",
            url="https://nature.org/spring",
            snippet="Seasonal shifts herald the arrival of new bird species in coastal areas.",
        )
        cat_arrival = categorize_source(s_arrival)
        self.assertNotIn(EvidenceCategory.COMPETITORS, cat_arrival.categories)

        # 'tam' should not match 'stamp'
        s_stamp = ResearchSource(
            id="s2",
            title="Postal History and Stamp Collections",
            url="https://history.org/stamps",
            snippet="Rare postage stamp collections command high values at international auctions.",
        )
        cat_stamp = categorize_source(s_stamp)
        self.assertNotIn(EvidenceCategory.MARKET_DEMAND, cat_stamp.categories)

        # Casual 'vs' without competitor platform context should not trigger competitors
        s_vs = ResearchSource(
            id="s3",
            title="Focus vs Distractions: Student Study Habits",
            url="https://psychologytoday.com/habits",
            snippet="Students often struggle when balancing focused study time vs phone distractions.",
        )
        cat_vs = categorize_source(s_vs)
        self.assertNotIn(EvidenceCategory.COMPETITORS, cat_vs.categories)

    def test_competitor_comparisons_and_rankings_categorized(self):
        # Test case matching src_3: comparisons, alternatives, and rankings between LuMay, Zapier, Make
        s_comp = ResearchSource(
            id="src_3",
            title="Top AI Workflow Automation Tools Compared: Zapier vs Make vs LuMay AI",
            url="https://techadvisor.org/automation-rankings",
            snippet="Our team evaluated LuMay AI, Zapier, Make, EffectiveSoft and Sketch Development, including platform comparisons and rankings for small business workflows.",
            source_domain="techadvisor.org",
        )
        categorized = categorize_source(s_comp)
        self.assertIn(EvidenceCategory.COMPETITORS, categorized.categories)
        self.assertFalse(categorized.is_uncategorised)

    def test_promotional_rankings_flagged_with_caveat(self):
        # Promotional claims must be accompanied by an epistemic caveat
        s_promo = ResearchSource(
            id="s_promo",
            title="Best Automation Software: Market Leader Review",
            url="https://software-picks.com/best",
            snippet="LuMay AI is our top choice and market leader, ranking #1 for small business automation.",
            source_domain="software-picks.com",
        )
        categorized = categorize_source(s_promo)
        self.assertIn(EvidenceCategory.COMPETITORS, categorized.categories)
        self.assertIsNotNone(categorized.epistemic_caveat)
        self.assertIn("Promotional rankings and vendor claims", categorized.epistemic_caveat)

    def test_market_adoption_statistics_categorized_as_market_demand(self):
        # Test case matching src_5: claim about AI adoption among US small businesses with 66% adoption rate
        s_adoption = ResearchSource(
            id="src_5",
            title="Small Business AI Adoption Survey",
            url="https://bizjournals.com/ai-stats",
            snippet="A recent survey found AI adoption among US small businesses reached a 66% adoption rate across operations.",
            source_domain="bizjournals.com",
        )
        categorized = categorize_source(s_adoption)
        self.assertIn(EvidenceCategory.MARKET_DEMAND, categorized.categories)
        self.assertFalse(categorized.is_uncategorised)
        self.assertIsNotNone(categorized.epistemic_caveat)
        self.assertIn("Adoption figures, survey percentages, and spending trends represent reported cohort findings", categorized.epistemic_caveat)

    def test_generic_shared_vocabulary_produces_topic_overlap_not_corroboration(self):
        # Two sources sharing only generic industry terms (business, automation, platform, tools)
        s1 = ResearchSource(
            id="s1",
            title="Modern Business Automation Platforms",
            url="https://tech-portal-a.org/tools",
            snippet="Choosing the best automation platform and tools helps modern business workflows.",
            source_domain="tech-portal-a.org",
        )
        s2 = ResearchSource(
            id="s2",
            title="Software Tools for Digital Business",
            url="https://tech-portal-b.org/software",
            snippet="Modern business teams rely on software automation platforms and digital tools.",
            source_domain="tech-portal-b.org",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        # Must NOT be in preliminary_corroborations
        self.assertEqual(len(corroborations), 0)
        # MUST be in topic_overlaps
        self.assertEqual(len(topic_overlaps), 1)
        self.assertEqual(topic_overlaps[0].corroboration_status, "topic_overlap")
        self.assertIn("Shared topic vocabulary", topic_overlaps[0].claim_summary)
        self.assertIn("represents topic overlap, not corroboration", topic_overlaps[0].disclaimer)

    def test_shared_generic_phrase_does_not_qualify_as_corroboration(self):
        # Both share "ai automation for businesses", which is entirely generic vocabulary
        s1 = ResearchSource(
            id="s1",
            title="Platform Overview",
            url="https://alpha.org/overview",
            snippet="We provide workflow automation tools and software for digital businesses.",
            source_domain="alpha.org",
        )
        s2 = ResearchSource(
            id="s2",
            title="Industry Trends",
            url="https://beta.org/trends",
            snippet="Digital teams seek workflow automation tools and software for modern enterprises.",
            source_domain="beta.org",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        self.assertEqual(len(corroborations), 0)
        self.assertEqual(len(topic_overlaps), 1)

    def test_shared_percentage_alone_does_not_qualify_as_corroboration(self):
        # Both mention 40%, but on completely unrelated topics with no shared specific concepts
        s1 = ResearchSource(
            id="s1",
            title="Retail Clothing Discounts",
            url="https://fashion-daily.com/sales",
            snippet="Retail apparel stores announced an average 40% discount on summer clothing lines.",
            source_domain="fashion-daily.com",
        )
        s2 = ResearchSource(
            id="s2",
            title="Airport Flight Delay Statistics",
            url="https://aviation-watch.org/delays",
            snippet="Aviation regulators report that over 40% of international airline departures experienced severe delays.",
            source_domain="aviation-watch.org",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        self.assertEqual(len(corroborations), 0)
        self.assertEqual(len(topic_overlaps), 0)

    def test_specific_shared_concepts_produce_preliminary_corroboration(self):
        # Both make a specific claim about small business AI workflow automation reducing manual bookkeeping errors
        s1 = ResearchSource(
            id="s1",
            title="AI Workflow Automation in Accounting",
            url="https://accountingtoday.com/ai-report",
            snippet="Small businesses adopting AI workflow automation report reducing manual bookkeeping errors by 40 percent.",
            source_domain="accountingtoday.com",
            published_date="2026-03-01",
        )
        s2 = ResearchSource(
            id="s2",
            title="State of Small Business Automation",
            url="https://techrepublic.com/automation-survey",
            snippet="Survey of small businesses shows AI workflow automation reduces manual bookkeeping errors and saves hours.",
            source_domain="techrepublic.com",
            published_date="2026-03-05",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        self.assertEqual(len(corroborations), 1)
        corr = corroborations[0]
        self.assertEqual(corr.corroboration_status, "preliminarily_corroborated")
        self.assertEqual(corr.domain_count, 2)
        self.assertIn("lexical matching cannot establish semantic agreement", corr.disclaimer)

    def test_opposing_polarity_and_contradictions_not_corroborated(self):
        s_pos = ResearchSource(
            id="s_pos",
            title="AI Workflow Automation Study",
            url="https://domain-a.org/study",
            snippet="AI workflow automation dramatically reduces accounting errors in small businesses.",
            source_domain="domain-a.org",
        )
        s_neg = ResearchSource(
            id="s_neg",
            title="AI Workflow Automation Concerns",
            url="https://domain-b.org/study",
            snippet="AI workflow automation does not reduce accounting errors in small businesses.",
            source_domain="domain-b.org",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s_pos, s_neg])
        self.assertEqual(len(corroborations), 0)
        self.assertEqual(len(topic_overlaps), 0)

    def test_subdomains_of_same_organization_treated_as_single_domain(self):
        s1 = ResearchSource(
            id="s1",
            title="Automation Part 1",
            url="https://blog.example.com/part1",
            snippet="Small businesses adopting AI workflow automation report reducing manual bookkeeping errors.",
            source_domain="blog.example.com",
        )
        s2 = ResearchSource(
            id="s2",
            title="Automation Part 2",
            url="https://news.example.com/part2",
            snippet="Small businesses adopting AI workflow automation report reducing manual bookkeeping errors.",
            source_domain="news.example.com",
        )
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        self.assertEqual(len(corroborations), 1)
        self.assertEqual(corroborations[0].corroboration_status, "uncorroborated_single_domain")

    def test_short_snippets_not_falsely_marked_as_syndicated(self):
        s1 = ResearchSource(
            id="s1",
            title="Brief Note",
            url="https://site-a.org/brief",
            snippet="Workflow automation software update available.",
            source_domain="site-a.org",
        )
        s2 = ResearchSource(
            id="s2",
            title="Quick Notice",
            url="https://site-b.org/brief",
            snippet="Workflow automation software release notes.",
            source_domain="site-b.org",
        )
        self.assertFalse(is_syndicated_or_duplicate(s1, s2))

    def test_syndicated_copies_with_sufficient_tokens_detected(self):
        text = "Acme releases autonomous enterprise workflow automation platform designed to eliminate complex spreadsheet errors and streamline team coordination."
        s1 = ResearchSource(
            id="s1",
            title="Acme Automation Release Announcement",
            url="https://distribution-portal.org/acme",
            snippet=text,
            source_domain="distribution-portal.org",
        )
        s2 = ResearchSource(
            id="s2",
            title="Acme Automation Release Announcement",
            url="https://mirror-news.com/acme",
            snippet=text,
            source_domain="mirror-news.com",
        )
        self.assertTrue(is_syndicated_or_duplicate(s1, s2))
        corroborations, topic_overlaps = detect_claim_corroboration([s1, s2])
        self.assertEqual(len(corroborations), 1)
        self.assertEqual(corroborations[0].corroboration_status, "uncorroborated_syndicated_or_duplicate")

    def test_metadata_quality_assessment_and_separation_of_truth(self):
        complete_source = ResearchSource(
            id="s_comp",
            title="Verified Market Report Title",
            url="https://research-firm.com/report-2026",
            snippet="Comprehensive analysis of enterprise software adoption across modern small businesses in North America.",
            source_domain="research-firm.com",
            published_date="2026-02-15",
            provider_score=0.94,
        )
        assessment = assess_source_metadata(complete_source)

        self.assertTrue(assessment.metadata_completeness.is_complete)
        self.assertEqual(assessment.source_transparency.provenance_rating, "traceable")
        self.assertEqual(assessment.search_relevance.raw_score, 0.94)
        self.assertEqual(assessment.factual_confidence.status, "not_assessed")
        self.assertIn("Factual truth cannot be determined from search snippets", assessment.factual_confidence.explanation)

    def test_research_gaps_identifies_missing_categories_and_dates(self):
        s1 = ResearchSource(
            id="s1",
            title="Future of Generative AI",
            url="https://trendspotter.io/future",
            snippet="The rapid rise of generative ai marks a technology shift across creative disciplines.",
            source_domain="trendspotter.io",
            published_date=None,
        )
        assessments = [assess_source_metadata(s1)]
        categorized = [categorize_source(s1)]
        corroborations, topic_overlaps = detect_claim_corroboration([s1])

        gaps = identify_research_gaps(categorized, assessments, corroborations)
        gap_types = [g.gap_type for g in gaps]

        missing_cats = [g.category for g in gaps if g.gap_type == "missing_category"]
        self.assertIn(EvidenceCategory.MARKET_DEMAND, missing_cats)
        self.assertIn(EvidenceCategory.CUSTOMER_PROBLEMS, missing_cats)
        self.assertIn(EvidenceCategory.COMPETITORS, missing_cats)
        self.assertIn("no_publication_dates", gap_types)

    def test_matching_metric_requires_subject_and_outcome_alignment(self):
        adoption = extract_metric_propositions("66% of small businesses adopted AI tools for customer support.")
        investment = extract_metric_propositions("66% of small businesses increased investment in AI infrastructure.")
        self.assertEqual(find_matching_metrics(adoption, investment), [])

        same_claim_a = extract_metric_propositions("AI automation reduced manual bookkeeping errors by 40% for small firms.")
        same_claim_b = extract_metric_propositions("AI automation reduced manual bookkeeping errors by 40% across small firms.")
        self.assertEqual(len(find_matching_metrics(same_claim_a, same_claim_b)), 1)

    def test_market_demand_requires_empirical_signal(self):
        vague = ResearchSource(
            id="vague", title="The AI Automation Market Opportunity",
            url="https://example.com/opportunity",
            snippet="There is growing demand for AI automation tools among businesses.",
            source_domain="example.com",
        )
        categorized = categorize_source(vague)
        self.assertNotIn(EvidenceCategory.MARKET_DEMAND, categorized.categories)

        empirical = ResearchSource(
            id="empirical", title="Small Business AI Adoption Survey",
            url="https://example.org/adoption",
            snippet="A survey found that 66% of small businesses now use AI tools.",
            source_domain="example.org",
        )
        empirical_category = categorize_source(empirical)
        self.assertIn(EvidenceCategory.MARKET_DEMAND, empirical_category.categories)

    def test_country_code_suffixes_do_not_merge_unrelated_organizations(self):
        self.assertFalse(are_same_organization("alpha.co.uk", "beta.co.uk"))
        self.assertTrue(are_same_organization("blog.example.co.uk", "news.example.co.uk"))


class EvidenceEndpointHttpTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_evaluate_valid_request_returns_200_and_expected_structure(self):
        payload = {
            "query": "2026 AI workflow automation opportunities for small businesses",
            "sources": [
                {
                    "title": "AI Workflow Automation in Accounting",
                    "url": "https://accountingtoday.com/ai-report",
                    "snippet": "Small businesses adopting AI workflow automation report reducing manual bookkeeping errors by 40 percent.",
                    "sourceDomain": "accountingtoday.com",
                    "publishedDate": "2026-03-01",
                    "score": 0.92,
                },
                {
                    "title": "State of Small Business Automation",
                    "url": "https://techrepublic.com/automation-survey",
                    "snippet": "Survey of small businesses shows AI workflow automation reduces manual bookkeeping errors and saves hours.",
                    "sourceDomain": "techrepublic.com",
                    "publishedDate": "2026-03-05",
                    "score": 0.89,
                },
            ],
        }
        response = self.client.post("/api/v1/research/evaluate", json=payload)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["query"], payload["query"])
        self.assertEqual(data["total_sources_received"], 2)
        self.assertEqual(data["valid_sources_analyzed"], 2)
        self.assertIn("source_assessments", data)
        self.assertIn("categorised_sources", data)
        self.assertIn("preliminary_corroborations", data)
        self.assertIn("topic_overlaps", data)
        self.assertIn("research_gaps", data)
        self.assertIn("epistemic_disclaimer", data)

    def test_evaluate_rejects_invalid_query_length(self):
        response = self.client.post("/api/v1/research/evaluate", json={"query": "ab", "sources": []})
        self.assertEqual(response.status_code, 422)

    def test_evaluate_handles_empty_sources_list(self):
        response = self.client.post("/api/v1/research/evaluate", json={"query": "valid query", "sources": []})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["total_sources_received"], 0)
        self.assertEqual(data["valid_sources_analyzed"], 0)
        self.assertEqual(len(data["source_assessments"]), 0)
        self.assertEqual(len(data["topic_overlaps"]), 0)
        self.assertGreaterEqual(len(data["research_gaps"]), 4)

    def test_evaluate_rejects_oversized_sources_list(self):
        oversized = [{"title": f"Source {i}", "url": f"https://example{i}.org", "snippet": "Snippet content"} for i in range(51)]
        response = self.client.post("/api/v1/research/evaluate", json={"query": "valid query", "sources": oversized})
        self.assertEqual(response.status_code, 422)

    def test_existing_endpoints_remain_functional(self):
        health_resp = self.client.get("/api/v1/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["status"], "ok")

        rec_resp = self.client.post("/api/v1/recommendations", json={"profile": {}, "opportunities": []})
        self.assertEqual(rec_resp.status_code, 422)


if __name__ == "__main__":
    unittest.main()
