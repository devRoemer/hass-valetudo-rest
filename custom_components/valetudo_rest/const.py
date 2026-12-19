"""Constants for the Valetudo REST integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "valetudo_rest"
MANUFACTURER = "Valetudo"

CONF_SSE = "use_sse"

# Polling for everything that is not pushed via SSE (consumables, stats, wifi, settings ...)
DEFAULT_SCAN_INTERVAL = timedelta(seconds=30)
# Consumables, total stats, wifi, segments, settings, updater: every Nth poll (10 x 30 s = 5 min)
# and right after any write from HA.
SLOW_POLL_EVERY = 10
# Attributes + map are pushed via SSE. If SSE is down they are polled with this interval.
FALLBACK_STATE_INTERVAL = timedelta(seconds=5)
# Valetudo writes ": sse-keep-alive" every 5 s on its SSE streams: 20 s of silence means the connection is dead
# (robot left Wi-Fi without closing it). Reconnect, and poll the map meanwhile.
SSE_READ_TIMEOUT = 20

VALETUDO_LATEST_RELEASE_API = "https://api.github.com/repos/Hypfer/Valetudo/releases/latest"
VALETUDO_RELEASES_URL = "https://github.com/Hypfer/Valetudo/releases"

# Capabilities
CAP_BASIC_CONTROL = "BasicControlCapability"
CAP_LOCATE = "LocateCapability"
CAP_FAN_SPEED = "FanSpeedControlCapability"
CAP_WATER_USAGE = "WaterUsageControlCapability"
CAP_OPERATION_MODE = "OperationModeControlCapability"
CAP_SEGMENTATION = "MapSegmentationCapability"
CAP_ZONE_CLEANING = "ZoneCleaningCapability"
CAP_GO_TO = "GoToLocationCapability"
CAP_CONSUMABLES = "ConsumableMonitoringCapability"
CAP_CURRENT_STATS = "CurrentStatisticsCapability"
CAP_TOTAL_STATS = "TotalStatisticsCapability"
CAP_WIFI = "WifiConfigurationCapability"
CAP_SPEAKER_VOLUME = "SpeakerVolumeControlCapability"
CAP_SPEAKER_TEST = "SpeakerTestCapability"
CAP_DND = "DoNotDisturbCapability"
CAP_AUTO_EMPTY_DOCK = "AutoEmptyDockManualTriggerCapability"
CAP_MOP_DOCK_CLEAN = "MopDockCleanManualTriggerCapability"
CAP_MOP_DOCK_DRY = "MopDockDryManualTriggerCapability"
CAP_MAPPING_PASS = "MappingPassCapability"
CAP_MAP_RESET = "MapResetCapability"
CAP_PENDING_MAP_CHANGE = "PendingMapChangeHandlingCapability"
CAP_QUIRKS = "QuirksCapability"

# GET {<field>: value} / PUT {<field>: value}, values from GET .../properties -> selects
MODE_CAPABILITIES: dict[str, tuple[str, str, str]] = {
    # capability: (translation_key, field, properties key); icons in icons.json
    "CarpetSensorModeControlCapability": ("carpet_sensor_mode", "mode", "supportedModes"),
    "CleanRouteControlCapability": ("clean_route", "route", "supportedRoutes"),
    "AutoEmptyDockAutoEmptyIntervalControlCapability": ("auto_empty_interval", "interval", "supportedIntervals"),
    "AutoEmptyDockAutoEmptyDurationControlCapability": ("auto_empty_duration", "duration", "supportedDurations"),
    "MopDockMopDryingTimeControlCapability": ("mop_drying_time", "duration", "supportedDurations"),
    "MopDockMopWashTemperatureControlCapability": ("mop_wash_temperature", "temperature", "supportedTemperatures"),
}

# Valetudo event class (without "ValetudoEvent") -> HA event type
EVENT_TYPES = {
    "DustBinFull": "dust_bin_full",
    "MopAttachmentReminder": "mop_attachment_reminder",
    "ConsumableDepleted": "consumable_depleted",
    "ErrorState": "error",
    "MissingResource": "missing_resource",
    "PendingMapChange": "pending_map_change",
    "ValetudoUpdated": "valetudo_updated",
    "ValetudoRuntimeError": "runtime_error",
}
EVENT_TYPE_OTHER = "other"
EVENT_INTERACTIONS = ["ok", "reset", "yes", "no"]

# Simple GET {"enabled": bool} / PUT {"action": "enable"|"disable"} capabilities -> switches
TOGGLE_CAPABILITIES: dict[str, str] = {
    # capability: translation_key; icons in icons.json
    "CarpetModeControlCapability": "carpet_mode",
    "KeyLockCapability": "key_lock",
    "ObstacleAvoidanceControlCapability": "obstacle_avoidance",
    "PetObstacleAvoidanceControlCapability": "pet_obstacle_avoidance",
    "CollisionAvoidantNavigationControlCapability": "collision_avoidant_navigation",
    "AutoEmptyDockAutoEmptyControlCapability": "auto_empty",
    "MopDockMopAutoDryingControlCapability": "mop_auto_drying",
    "ObstacleImagesCapability": "obstacle_images",
    "FloorMaterialDirectionAwareNavigationControlCapability": "floor_material_navigation",
    "MopExtensionControlCapability": "mop_extension",
    "MopTwistControlCapability": "mop_twist",
    "MopExtensionFurnitureLegHandlingControlCapability": "mop_furniture_legs",
    "CameraLightControlCapability": "camera_light",
    "PersistentMapControlCapability": "persistent_map",
}

# Preset state icons shipped in res/icons.js ("valetudo:<name>"). icons.json only takes mdi icons
# (hassfest), so these stay in the select; its mdi default for other values is in icons.json.
FAN_ICONS = {
    "off": "valetudo:fan-off",
    "min": "valetudo:fan-min",
    "low": "valetudo:fan-low",
    "medium": "valetudo:fan-medium",
    "high": "valetudo:fan-high",
    "max": "valetudo:fan-max",
    "turbo": "valetudo:fan-turbo",
}
WATER_ICONS = {
    "min": "valetudo:water-min",
    "low": "valetudo:water-low",
    "medium": "valetudo:water-medium",
    "high": "valetudo:water-high",
    "max": "valetudo:water-max",
}
MODE_ICONS = {
    "vacuum": "valetudo:mode-vacuum",
    "mop": "valetudo:mode-mop",
    "vacuum_and_mop": "valetudo:mode-vacuum-and-mop",
    "vacuum_then_mop": "valetudo:mode-vacuum-then-mop",
}

# Valetudo status -> HA VacuumActivity name
STATUS_TO_ACTIVITY = {
    "error": "error",
    "docked": "docked",
    "idle": "idle",
    "returning": "returning",
    "cleaning": "cleaning",
    "paused": "paused",
    "manual_control": "cleaning",
    "moving": "cleaning",
}
ACTIVE_STATUSES = {"cleaning", "returning", "moving", "manual_control"}
