"""Constants for the unofficial Narwal cloud integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "narwal_cloud"
NAME = "Narwal"

# Verified plain Freo Z10 product IDs from public Narwal mappings and physical
# EU hardware reports. Keep beta behavior limited to exact product IDs.
Z10_PRODUCT_IDS = frozenset({"OlkUn3oUCu", "tPQJmoIbEC"})

Z_ULTRA_PRODUCT_ID = "hEA7OEshlx"
MANUAL_PRODUCT_IDS = Z10_PRODUCT_IDS | {Z_ULTRA_PRODUCT_ID}

CLIENT_APPLICATION_ID = "2E3t5It3Dr"
CLIENT_APP_VERSION = "2.7.03"
CLIENT_VERSION_CODE = "175"

CONF_ACCESS_TOKEN = "access_token"
CONF_AUTH_METHOD = "auth_method"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_DEVICE_ID = "device_id"
CONF_PRODUCT_ID = "product_id"
CONF_DEVICE_NAME = "device_name"
CONF_CLIENT_UUID = "client_uuid"
CONF_SCAN_INTERVAL = "scan_interval"

AUTH_METHOD_ACCOUNT = "account"
AUTH_METHOD_TOKEN = "token"

DEFAULT_SCAN_INTERVAL = timedelta(seconds=1)
MIN_SCAN_INTERVAL_SECONDS = 1
MAX_SCAN_INTERVAL_SECONDS = 300
