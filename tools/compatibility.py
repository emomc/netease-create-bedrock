"""Shared checks and focused conversions for the supported NetEase content schema."""

import copy
import re

TRAIT_STATES = {
    "minecraft:placement_direction": {"minecraft:cardinal_direction": ["south", "west", "north", "east"]},
    "minecraft:placement_position": {"minecraft:block_face": ["down", "up", "north", "south", "west", "east"],
                                     "minecraft:vertical_half": ["bottom", "top"]},
}
BLOCK_STATE = re.compile(r"\b(?:q|query)\.block_state\(\s*['\"]([^'\"]+)['\"]\s*\)")
CORNERS = ["none", "inner_left", "inner_right", "outer_left", "outer_right"]


def replace_corner(value):
    if isinstance(value, str):
        return value.replace("minecraft:corner", "create:corner")
    if isinstance(value, list):
        return [replace_corner(v) for v in value]
    if isinstance(value, dict):
        return {k: replace_corner(v) for k, v in value.items()}
    return value


def fix_stair_traits(block):
    """Retain geometry and supported placement traits; drive corners from Mod Python."""
    description = block["description"]
    direction = description.get("traits", {}).get("minecraft:placement_direction", {})
    enabled = direction.get("enabled_states", [])
    if "minecraft:corner_and_cardinal_direction" not in enabled:
        return False
    direction["enabled_states"] = [v for v in enabled if v != "minecraft:corner_and_cardinal_direction"]
    direction.pop("blocks_to_corner_with", None)
    description["traits"].pop("minecraft:connection", None)
    description.setdefault("states", {})["create:corner"] = list(CORNERS)
    for key in ("components", "permutations"):
        if key in block:
            block[key] = replace_corner(block[key])
    block["components"]["netease:neighborchanged_sendto_script"] = {"value": True}
    block["components"]["netease:listen_block_remove"] = {"value": True}
    return True


def registered_states(block):
    states = dict(block["description"].get("states", {}))
    for trait, config in block["description"].get("traits", {}).items():
        for state in config.get("enabled_states", []):
            values = TRAIT_STATES.get(trait, {}).get(state)
            if values:
                states[state] = values
    return states


def state_references(value):
    if isinstance(value, str):
        yield from BLOCK_STATE.findall(value)
    elif isinstance(value, list):
        for child in value:
            yield from state_references(child)
    elif isinstance(value, dict):
        for child in value.values():
            yield from state_references(child)


def valid_unlock(value):
    if isinstance(value, dict):
        return value == {"context": "AlwaysUnlocked"}
    return isinstance(value, list) and bool(value) and all(
        isinstance(entry, dict) and "context" not in entry and
        isinstance(entry.get("item", entry.get("tag")), str) and
        bool(entry.get("item", entry.get("tag"))) for entry in value)


def fix_recipe_unlock(recipe):
    value = recipe.get("unlock")
    if isinstance(value, list) and len(value) == 1 and value[0] == {"context": "AlwaysUnlocked"}:
        recipe["unlock"] = {"context": "AlwaysUnlocked"}
        return True
    return False


def convert_feature(data):
    data = copy.deepcopy(data)
    data["format_version"] = "1.14.0"
    ore = data.get("minecraft:ore_feature")
    if ore:
        for rule in ore.get("replace_rules", []):
            rule["may_replace"] = [{"name": v} if isinstance(v, str) else v for v in rule["may_replace"]]
    return data
