"""Leisure Hub (LhWeb) pickleball for the crawl queue. The hourly job is all_sports.py."""

from sportscanner.crawlers.parsers.leisurehub.badminton.scraper import LeisureHubCrawler


class LeisureHubPickleballCrawler(LeisureHubCrawler):
    def __init__(self):
        super().__init__(category="Pickleball")
