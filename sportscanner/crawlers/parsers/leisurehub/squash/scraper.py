"""Leisure Hub (LhWeb) squash for the crawl queue. The hourly job is all_sports.py."""

from sportscanner.crawlers.parsers.leisurehub.badminton.scraper import LeisureHubCrawler


class LeisureHubSquashCrawler(LeisureHubCrawler):
    def __init__(self):
        super().__init__(category="Squash")
