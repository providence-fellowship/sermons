from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SERMON_DIR = DATA / "sermons"
TRANSCRIPT_DIR = DATA / "transcripts"

FEED_URL = "https://anchor.fm/s/74aab30/podcast/rss"
SPOTIFY_SHOW_URL = "https://open.spotify.com/show/4oSofM43XAo7ybS8xSE9Eh"
SITE_TITLE = "Providence Fellowship Sermons"
CHURCH_NAME = "Providence Fellowship"
CHURCH_URL = "https://providencefellowship.org"
SITE_URL = "https://sermons.providencefellowship.org"  # public address, used in link previews
TIMEZONE = "America/Chicago"
