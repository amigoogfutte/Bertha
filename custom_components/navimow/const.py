"""Constants for the Segway Navimow integration."""
from datetime import timedelta

DOMAIN = "navimow"

# OAuth Configuration
CLIENT_ID = "homeassistant"
CLIENT_SECRET = "57056e15-722e-42be-bbaa-b0cbfb208a52"
TOKEN_URL = "https://navimow-fra.ninebot.com/openapi/oauth/getAccessToken"
AUTH_BASE_URL = "https://navimow-h5-fra.willand.com/smartHome/login"
API_BASE_URL = "https://navimow-fra.ninebot.com/openapi"

CALLBACK_PATH = "/api/navimow/callback"

# Config entry data keys
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_EXPIRES_AT = "expires_at"

# Config entry options
CONF_DOCK_LATITUDE = "dock_latitude"
CONF_DOCK_LONGITUDE = "dock_longitude"
CONF_MAP_ROTATION = "map_rotation"

UPDATE_INTERVAL = timedelta(seconds=30)

# Raw vehicleState values reported by the API
OFFLINE_STATES = {"offline", "Offline"}
ERROR_STATES = {"Error", "error", "isLifted"}

# --- Bertha: zone experiment ---
CONF_ZONE_NAMES = "zone_names"

# Ways of asking for a zone in the StartStop command. The Navimow API is built
# on the Google smart home protocol, whose StartStop trait takes zones; none of
# these are documented by Segway, so the experiment tries them one by one.
ZONE_METHOD_ZONE_NAME = "zone_name"
ZONE_METHOD_ZONE_ID = "zone_id"
ZONE_METHOD_MULTIPLE_ZONES = "multiple_zones"
ZONE_METHOD_PARTITION_IDS = "partition_ids"
ZONE_METHODS = [
    ZONE_METHOD_ZONE_NAME,
    ZONE_METHOD_ZONE_ID,
    ZONE_METHOD_MULTIPLE_ZONES,
    ZONE_METHOD_PARTITION_IDS,
]

# How long to wait for the mower to confirm the requested zones once it mows
ZONE_CONFIRM_TIMEOUT = 90
