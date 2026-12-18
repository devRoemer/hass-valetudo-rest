"""Valetudo quirks known at the time of writing, by ID, for translated names and options.

Generated from the QuirkFactory files of Hypfer/Valetudo (backend/lib/robots/*/*QuirkFactory.js).
A quirk not listed here (newer Valetudo) keeps the English title and options the robot sends.
"""

from __future__ import annotations

import re

QUIRK_KEYS: dict[str, str] = {
    "a09a213f-703d-4b3e-aafe-af55356f2c45": "aggressive_erp_power_saving",  # dreame: ErP Power Saving
    "75af01c4-5c24-4cb3-9619-41b46b6ce333": "ai_obstacle_classification",  # midea: AI Obstacle Classification
    "3cdbd667-0729-4b18-8aa0-74dfc613e1c3": "automatic_lidar_tower_retraction",  # dreame: Automatic Lidar Tower Retraction
    "17d539ff-51d3-49be-8b9e-29aa1e9c8d39": "bridge_boost",  # midea: Threshold Boost
    "57ffd1d3-306e-4451-b89c-934ec917fe7e": "button_leds",  # roborock: Button LEDs
    "977c5972-1f12-4ef1-9622-ce71fd085193": "button_leds",  # viomi: Button LEDs
    "9450a668-88d7-4ff3-9455-a78b485fb33b": "carpet_detection_auto_deep_cleaning",  # dreame: Deep carpet cleaning
    "3d6cd658-c72a-48d9-ba54-38cf2d26e2f6": "carpet_first",  # dreame: Carpet First
    "4b100fec-08d5-4227-9edf-eb0198d6ea20": "carpet_first",  # midea: Carpet First
    "f8cb91ab-a47a-445f-b300-0aac0d4937c0": "carpet_mode_sensitivity",  # dreame: Carpet Mode Sensitivity
    "afa79ff9-2078-4d39-b960-c61c2baa42b1": "charging_limit",  # dreame: Charging Limit
    "ef7a7a7f-370b-485d-80fb-704206a9b354": "cliff_sensors",  # midea: Cliff Sensors
    "d2ad3f99-c1b0-4195-9a98-4f13bdb0f1e8": "deep_carpet_cleaning",  # midea: Deep Carpet Cleaning
    "4a52e16b-3c73-479d-b308-7f0bbdde0884": "detach_mops",  # dreame: Detach Mops
    "3e1b0851-3a5a-4943-bea6-dea3d7284bff": "drain_internal_water_tank",  # dreame: Drain internal water tank
    "78d15359-c431-4602-99ed-17fd74a6d91d": "dustbag_auto_drying",  # dreame: Dustbag Auto-Drying
    "9e194ec7-bc25-4187-8163-b796f213c3c3": "dustbag_drying",  # dreame: Dustbag Drying
    "8f6a7013-794e-40d9-9bbe-8fdeed7c0b9d": "edge_extension_frequency",  # dreame: Edge Extension: Frequency
    "017c40b7-dc24-48e8-a6e0-19d66528fa6d": "fan_speed_one_time_turbo",  # dreame: Fan Speed Turbo
    "afa83002-87db-43bb-b8ff-e4b38863a5d3": "hair_cutting",  # midea: Hair Cutting
    "224b6a0a-1a51-48d7-9d4d-61645399d368": "hair_cutting_one_time_turbo",  # midea: Hair Cutting Turbo
    "a8fcf6a3-80ed-4149-89ef-d81936b8e080": "hurdle_crossing_mode",  # dreame: Hurdle Crossing Mode
    "f3ff1c65-9fe7-4312-b196-83ce91107fe8": "increased_carpet_avoidance",  # midea: Increased Carpet Avoidance
    "3e467ac1-7d14-4e66-b09b-8d0554a3194e": "manual_map_segment_trigger",  # roborock: Manual map segment trigger
    "ae753798-aa4f-4b35-a60c-91e7e5ae76f3": "mop_dock_auto_repair_trigger",  # dreame: Mop Dock Auto Repair
    "42c7db4b-2cad-4801-a526-44de8944a41f": "mop_dock_cleaning_process_trigger",  # dreame: Mop Dock Cleaning Process
    "a2a03d42-c710-45e5-b53a-4bc62778589f": "mop_dock_detergent",  # dreame: Detergent
    "a6709b18-57af-4e11-8b4c-8ae33147ab34": "mop_dock_mop_cleaning_frequency",  # dreame: Mop Cleaning Frequency
    "12ec228f-6aae-4ba1-b85a-aa090ae4eb3e": "mop_dock_mop_cleaning_frequency",  # midea: Mop Cleaning Frequency
    "c50d98fb-7e29-4d09-a577-70c95ac33239": "mop_dock_mop_cleaning_frequency",  # roborock: Mop Dock Mop Cleaning Frequency
    "b4ca6500-a461-49cb-966a-4726a33ad3df": "mop_dock_mop_cleaning_mode",  # roborock: Mop Dock Mop Cleaning Mode
    "6afbb882-c4c4-4672-b008-887454e6e0d1": "mop_dock_mop_only_mode",  # dreame: Mop Only
    "8aa6f147-dbcc-44f6-a9f9-2a7f4fb59c7e": "mop_dock_self_cleaning_frequency",  # midea: Mop Dock Self-cleaning Frequency
    "7f97b603-967f-44f0-9dfb-35bcdc21f433": "mop_dock_uv_treatment",  # dreame: Wastewater UV Treatment
    "2d4ce805-ebf7-4dcf-b919-c5fe4d4f2de3": "mop_dock_water_usage",  # dreame: Mop Dock Mop Wash Intensity
    "c0ccbdfe-c942-41ac-a770-ad1efdc98f8b": "mop_dock_water_usage",  # midea: Mop Dock Mop Wash Intensity
    "66adac0f-0a16-4049-b6ac-080ef702bb39": "mop_dock_wet_dry_switch",  # dreame: Pre-Wet Mops
    "15f0a896-c563-4560-b897-a586bd33a312": "obstacle_retry_clean_later",  # dreame: Obstacle Retry Clean Later
    "061b826c-417c-46a0-b6ad-807260cd4f70": "outline_mode",  # viomi: Vacuum only around the edges
    "96a98473-d60c-4ed9-8ef4-b71f023085a0": "quiet_auto_empty",  # midea: Quiet Auto-Empty
    "e560d60c-76de-4ccc-8c01-8ccbcece850e": "side_brush_extend",  # dreame: Edge Extension: Side Brush
    "d23d7e7e-ef74-42a6-8a0a-4163742e437b": "side_brush_on_carpet",  # dreame: Side Brush on Carpet
    "d4688a29-a6e4-43c2-ab3a-08ddae40655c": "stain_cleaning",  # midea: Stain Cleaning
    "be8d6b24-65e0-42ce-8ee4-3739c407c988": "status_led",  # dreame: Status LED
    "1daf5179-0689-48a5-8f1b-0a23e11836dc": "status_led",  # roborock: Status LED
    "2fa33876-f5ad-444d-9084-d51eb7be4670": "threshold_recognition",  # midea: Threshold Recognition
    "86094736-d66e-40c3-807c-3f5ef33cbf09": "water_hookup_test_trigger",  # dreame: Water Hookup Test
}


def option_key(option: str) -> str:
    """Translation key of a quirk option: "100%" -> "100", "Missing detergent cartridge" -> "missing_detergent_cartridge"."""
    return re.sub(r"[^a-z0-9]+", "_", str(option).lower()).strip("_") or "empty"
