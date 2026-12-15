"""Constants for the Suzhou HKCW integration."""

from datetime import timedelta

DOMAIN = "suzhou_hkcw"
NAME = "苏州清源华衍水务"
CONF_OPENID = "openid"

BASE_URL = "http://svr07.sz-hkcw.com"
REQUEST_TIMEOUT = 30
HISTORY_MONTHS = 6
HISTORY_ARCHIVE_LIMIT = 36
SCAN_INTERVAL = timedelta(hours=6)
