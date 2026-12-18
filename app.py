import os
import re
import time
import threading
import logging
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template_string

MOVIE_URL = os.getenv("MOVIE_URL", "https://starcineplex.com/movies/avengers-doomsday")
CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "60")))
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
START_DATE = os.getenv("START_DATE", "2026-12-22").strip()
DAYS_AHEAD = max(1, min(120, int(os.getenv("DAYS_AHEAD", "45"))))

BRANCHES = {
    "Bashundhara City": ["bashundhara", "panthapath"],
    "SKS Tower": ["sks tower", "sks"],
    "Sony Square": ["sony square", "sony"],
    "Shimanto Shambhar": ["shimanto shambhar", "shimanto shambhar"],
    "Centrepoint": ["centrepoint", "centerpoint"],
    "Bangladesh Military Museum": ["military museum", "bijoy sarani", "bijoy shoroni"],
    "Shimanto Tower": ["shimanto tower", "narayanganj"],
    "Bali Arcade": ["bali arcade"],
    "Finlay Square": ["finlay square", "chattogram"],
}

BOOKING_WORDS = ("book", "booking", "book now", "book tickets", "buy tickets", "select showtime", "choose seats", "available", "ticket")
TIME_RE = re.compile(r"\b(?:[01]?\d|2[0-3])[:.]\d{2}\s*(?:am|pm)?\b", re.I)
ATMOS_RE = re.compile(r"\b(atmos|dolby\s*atmos)\b", re.I)
