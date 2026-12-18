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

# Simple GET {"enabled": bool} / PUT {"action": "enable"|"disable"} capabilities -> switches
TOGGLE_CAPABILITIES: dict[str, tuple[str, str]] = {
    # capability: (translation_key, icon)
    "CarpetModeControlCapability": ("carpet_mode", "mdi:rug"),
    "KeyLockCapability": ("key_lock", "mdi:lock"),
    "ObstacleAvoidanceControlCapability": ("obstacle_avoidance", "mdi:cone"),
    "PetObstacleAvoidanceControlCapability": ("pet_obstacle_avoidance", "mdi:paw"),
    "CollisionAvoidantNavigationControlCapability": ("collision_avoidant_navigation", "mdi:car-brake-alert"),
    "AutoEmptyDockAutoEmptyControlCapability": ("auto_empty", "mdi:delete-restore"),
    "MopDockMopAutoDryingControlCapability": ("mop_auto_drying", "mdi:weather-windy"),
    "ObstacleImagesCapability": ("obstacle_images", "mdi:camera"),
    "FloorMaterialDirectionAwareNavigationControlCapability": ("floor_material_navigation", "mdi:texture-box"),
    "MopExtensionControlCapability": ("mop_extension", "mdi:arrow-expand-horizontal"),
    "MopTwistControlCapability": ("mop_twist", "mdi:rotate-right"),
    "MopExtensionFurnitureLegHandlingControlCapability": ("mop_furniture_legs", "mdi:table-furniture"),
    "CameraLightControlCapability": ("camera_light", "mdi:flashlight"),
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

# Icons shipped in res/icons.js, usable as "valetudo:<name>"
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
