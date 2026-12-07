"""Recipe selection and processing work, independent of Mod Python APIs."""

import math
from createNetease.generated import DATA


def item_name(item):
    return (item or {}).get("newItemName", (item or {}).get("itemName", "minecraft:air"))


def new_item(name, count=1):
    return {"newItemName": name, "newAuxValue": 0, "count": count}


def single_recipe(machine, item):
    name = item_name(item)
    if machine == "create:millstone":
        return DATA["millstone"].get(name)
    if machine == "create:mechanical_press":
        for recipe in DATA["press"]:
            if recipe["input"] == name:
                return {"duration": 100, "output": [{"item": recipe["result"], "count": 1}]}
    return None


def mixer_recipe(items, heated=False):
    counts = {}
    for item in items:
        name = item_name(item)
        counts[name] = counts.get(name, 0) + item.get("count", 0)
    for recipe in DATA["mixer"]:
        if recipe.get("fluidInput") or recipe.get("fluidOutput"):
            continue
        if recipe.get("requiresHeat") and not heated:
            continue
        if all(counts.get(name, 0) >= count for name, count in recipe["input"].items()):
            return recipe
    return None


def consume_ingredients(items, ingredients):
    remaining = dict(ingredients)
    result = []
    for original in items:
        item = dict(original)
        name = item_name(item)
        amount = min(item.get("count", 0), remaining.get(name, 0))
        remaining[name] = remaining.get(name, 0) - amount
        item["count"] -= amount
        if item["count"] > 0:
            result.append(item)
    if any(v > 0 for v in remaining.values()):
        raise ValueError("Recipe input changed before commit")
    return result


def required_ticks(rpm, duration):
    if not rpm:
        return None
    return int(math.ceil(duration / max(1.0, min(512.0, abs(rpm) / 16.0)))) + 1
