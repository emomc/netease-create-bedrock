"""Validate pack formats, closed references and Python syntax without the game SDK."""

import ast
import json
from pathlib import Path
import sys

from PIL import Image
from compatibility import registered_states, state_references, TRAIT_STATES, valid_unlock
from item_geometry import coplanar_overlaps

ROOT = Path(__file__).resolve().parents[1]
BP = ROOT / "behavior_pack_uukvKIvR"
RP = ROOT / "resource_pack_twYOSHW3"
BASELINE = (1, 21, 120)


def main():
    errors, warnings = [], []
    documents, blocks, items, geometries = {}, {}, {}, {}
    animations, animation_controllers, render_controllers = set(), set(), set()
    for pack in (BP, RP):
        for path in pack.rglob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception as exc:
                errors.append("%s: %s" % (path.relative_to(ROOT), exc))
                continue
            documents[path] = data
            if not isinstance(data, dict):
                continue
            animations.update(data.get("animations", {}))
            animation_controllers.update(data.get("animation_controllers", {}))
            render_controllers.update(data.get("render_controllers", {}))
            version = data.get("format_version")
            if isinstance(version, str) and tuple(map(int, version.split("."))) > BASELINE:
                errors.append("Format too new: " + str(path.relative_to(ROOT)))
            for kind, registry in (("block", blocks), ("item", items)):
                definition = data.get("minecraft:" + kind)
                if definition:
                    identifier = definition["description"]["identifier"]
                    if identifier in registry:
                        errors.append("Duplicate " + kind + ": " + identifier)
                    registry[identifier] = definition
            for geo in data.get("minecraft:geometry", []):
                identifier = geo["description"]["identifier"]
                if identifier in geometries:
                    errors.append("Duplicate geometry: " + identifier)
                geometries[identifier] = geo
    for path in BP.rglob("*.py"):
        try:
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        except SyntaxError as exc:
            errors.append("%s: %s" % (path.relative_to(ROOT), exc))
    manifests = [documents[p / "manifest.json"] for p in (BP, RP)]
    uuids = []
    for manifest in manifests:
        header = manifest["header"]
        uuids.append(header["uuid"])
        if tuple(header["min_engine_version"]) > BASELINE:
            errors.append("Manifest engine version too new")
        for module in manifest["modules"]:
            uuids.append(module["uuid"])
            if module["version"] != header["version"]:
                errors.append("Manifest/module version mismatch")
            if module["type"] == "script":
                errors.append("International JavaScript module remains")
    if len(uuids) != len(set(uuids)):
        errors.append("Duplicate UUID")
    if manifests[0]["dependencies"] != [{"uuid": manifests[1]["header"]["uuid"], "version": manifests[1]["header"]["version"]}]:
        errors.append("Behavior/resource dependency mismatch")
    if not documents or len(blocks) != 308 or len(items) != 54:
        errors.append("Incomplete source inventory")
    atlases = {name: documents[RP / "textures" / (name + ".json")]["texture_data"]
               for name in ("terrain_texture", "item_texture")}

    def texture_paths(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for entry in value:
                for result in texture_paths(entry):
                    yield result
        elif isinstance(value, dict):
            if "path" in value:
                yield value["path"]
            elif "textures" in value:
                for result in texture_paths(value["textures"]):
                    yield result

    for atlas in atlases.values():
        for key, entry in atlas.items():
            for texture in texture_paths(entry):
                if not any((RP / (texture + ext)).is_file() for ext in (".png", ".tga", ".jpg")):
                    errors.append("Missing texture file: %s -> %s" % (key, texture))

    def check_texture(texture, identifier):
        if not isinstance(texture, str) or not any((RP / (texture + ext)).is_file() for ext in (".png", ".tga", ".jpg")):
            errors.append("Missing auxiliary texture: %s -> %s" % (identifier, texture))

    particle_count, attachable_count = 0, 0
    for path, data in documents.items():
        if not isinstance(data, dict):
            continue
        particle = data.get("particle_effect")
        if particle:
            particle_count += 1
            identifier = particle["description"]["identifier"]
            check_texture(particle["description"]["basic_render_parameters"]["texture"], identifier)
            speed = particle.get("components", {}).get("minecraft:particle_initial_speed")
            if speed is not None and not (isinstance(speed, (int, float, str)) or
                                          isinstance(speed, list) and len(speed) == 3 and
                                          all(isinstance(v, (int, float, str)) for v in speed)):
                errors.append("Invalid particle speed shape: " + identifier)
        attachable = data.get("minecraft:attachable")
        if attachable:
            attachable_count += 1
            description = attachable["description"]
            identifier = description["identifier"]
            for texture in description.get("textures", {}).values():
                check_texture(texture, identifier)
            for geometry in description.get("geometry", {}).values():
                if geometry not in geometries:
                    errors.append("Missing attachable geometry: %s -> %s" % (identifier, geometry))
            for animation in description.get("animations", {}).values():
                if animation not in animations and animation not in animation_controllers:
                    errors.append("Missing attachable animation: %s -> %s" % (identifier, animation))
            for controller in description.get("render_controllers", []):
                names = controller if isinstance(controller, dict) else [controller]
                for name in names:
                    if name not in render_controllers and name not in ("controller.render.default", "controller.render.armor"):
                        errors.append("Missing attachable render controller: %s -> %s" % (identifier, name))
        for identifier, definition in data.get("sound_definitions", {}).items():
            for sound in definition.get("sounds", []):
                name = sound if isinstance(sound, str) else sound["name"]
                if not any((RP / (name + ext)).is_file() for ext in (".ogg", ".wav", ".fsb")):
                    errors.append("Missing sound file: %s -> %s" % (identifier, name))

    def component_refs(c, identifier):
        geo = c.get("minecraft:geometry")
        if geo:
            geo_id = geo if isinstance(geo, str) else geo["identifier"]
            if geo_id not in geometries and geo_id != "minecraft:geometry.full_block":
                errors.append("Missing geometry: %s -> %s" % (identifier, geo_id))
            if isinstance(geo, dict) and geo_id in geometries:
                names = {b["name"] for b in geometries[geo_id]["bones"]}
                for bone in geo.get("bone_visibility", {}):
                    if bone not in names:
                        errors.append("Missing geometry bone: %s -> %s" % (identifier, bone))
        for material in c.get("minecraft:material_instances", {}).values():
            if isinstance(material, dict) and material.get("texture") not in atlases["terrain_texture"]:
                errors.append("Unregistered terrain texture: " + identifier + " -> " + str(material.get("texture")))
        visual = c.get("minecraft:item_visual")
        if visual:
            visual_geometry = visual.get("geometry")
            visual_id = (visual_geometry.get("identifier") if isinstance(visual_geometry, dict)
                         else visual_geometry)
            if visual_id and visual_id.endswith(".netease_item") and visual_id in geometries:
                overlaps = coplanar_overlaps(geometries[visual_id])
                if overlaps:
                    errors.append("Coplanar item geometry faces: %s -> %d" %
                                  (identifier, len(overlaps)))
            component_refs({"minecraft:geometry": visual.get("geometry"),
                            "minecraft:material_instances": visual.get("material_instances", {})}, identifier + " (item)")
        for key in c:
            if key.startswith("create:"):
                errors.append("Unported custom component: " + identifier + " -> " + key)

    max_bits = 0
    for identifier, block in blocks.items():
        states = registered_states(block)
        for trait, definition in block["description"].get("traits", {}).items():
            if trait not in TRAIT_STATES:
                errors.append("Unsupported trait: %s -> %s" % (identifier, trait))
            for name in definition.get("enabled_states", []):
                if name not in TRAIT_STATES.get(trait, {}):
                    errors.append("Unsupported trait state: %s -> %s" % (identifier, name))
        for name in set(state_references(block)) - set(states):
            errors.append("Unregistered block state: %s -> %s" % (identifier, name))
        bits = sum((len(v) - 1).bit_length() for v in states.values())
        max_bits = max(max_bits, bits)
        if bits > 16 or any(not isinstance(v, list) or not v or len(v) > 16 for v in states.values()):
            errors.append("State budget exceeded: " + identifier)
        component_refs(block["components"], identifier)
        for permutation in block.get("permutations", []):
            component_refs(permutation["components"], identifier)
        loot = block["components"].get("minecraft:loot")
        if loot and not (BP / loot).is_file():
            errors.append("Missing loot table: " + loot)
    for identifier, item in items.items():
        icon = item["components"].get("minecraft:icon")
        if icon and icon not in atlases["item_texture"]:
            errors.append("Missing item icon: " + identifier + " -> " + str(icon))
        placer = item["components"].get("minecraft:block_placer")
        if placer and placer["block"] not in blocks:
            errors.append("Invalid block placer: " + identifier)
        if identifier == "create:mechanical_belt" and placer:
            errors.append("Belt has a placement path outside the assembly handler")
    registry = set(blocks) | set(items)
    recipe_count = 0

    def recipe_refs(data):
        if isinstance(data, dict):
            for key, value in data.items():
                if key == "item" and isinstance(value, str) and value.startswith("create:") and value not in registry:
                    errors.append("Unregistered recipe item: " + value)
                recipe_refs(value)
        elif isinstance(data, list):
            for value in data:
                recipe_refs(value)

    for path, data in documents.items():
        if BP / "loot_tables" in path.parents:
            recipe_refs(data)
        if BP / "recipes" not in path.parents:
            continue
        recipe_count += 1
        recipe_refs(data)
        for key, recipe in data.items():
            if key.startswith("minecraft:recipe_") and not valid_unlock(recipe.get("unlock")):
                errors.append("Recipe has invalid unlock shape: " + str(path.relative_to(ROOT)))
    features = {}
    feature_rules = {}
    for path, data in documents.items():
        if BP not in path.parents or not isinstance(data, dict):
            continue
        if BP / "features" in path.parents or BP / "feature_rules" in path.parents:
            errors.append("Worldgen file outside NetEase directories: " + str(path.relative_to(ROOT)))
        for kind, value in data.items():
            if kind.endswith("_feature") and isinstance(value, dict) and "description" in value:
                identifier = value["description"]["identifier"]
                features[identifier] = value
                if path.parent != BP / "netease_features" or path.stem != identifier.split(":")[-1]:
                    errors.append("Invalid feature path: " + str(path.relative_to(ROOT)))
                if data["format_version"] != "1.14.0":
                    errors.append("Invalid NetEase feature format: " + identifier)
                for rule in value.get("replace_rules", []):
                    name = rule["places_block"] if isinstance(rule["places_block"], str) else rule["places_block"]["name"]
                    if name.startswith("create:") and name not in registry:
                        errors.append("Feature places unregistered block: " + name)
                    if any(not isinstance(v, dict) or not v.get("name") for v in rule["may_replace"]):
                        errors.append("Invalid feature block descriptors: " + identifier)
            elif kind == "minecraft:feature_rules":
                identifier = value["description"]["identifier"]
                feature_rules[identifier] = value
                if path.parent != BP / "netease_feature_rules" or path.stem != identifier.split(":")[-1]:
                    errors.append("Invalid feature rule path: " + str(path.relative_to(ROOT)))
                if data["format_version"] != "1.14.0":
                    errors.append("Invalid NetEase feature rule format: " + identifier)
    for identifier, rule in feature_rules.items():
        feature = rule["description"]["places_feature"]
        if feature not in features:
            errors.append("Missing referenced feature: %s -> %s" % (identifier, feature))
    if len(features) != 6 or len(feature_rules) != 6:
        errors.append("Incomplete worldgen registry")
    groups = documents[BP / "netease_group" / "group_config.json"]["groups"]
    assigned = set()
    for group in groups:
        if len(group["list"]) < 2 or group["icon"] not in group["list"]:
            errors.append("Invalid creative group: " + group["group_name"])
        for identifier in group["list"]:
            if identifier not in registry or identifier in assigned:
                errors.append("Invalid/repeated group item: " + identifier)
            assigned.add(identifier)
    png_count = 0
    for path in RP.rglob("*.png"):
        try:
            with Image.open(path) as image:
                image.verify()
            png_count += 1
        except Exception as exc:
            errors.append("Invalid PNG: %s: %s" % (path.relative_to(ROOT), exc))
    for module in ("__init__.py", "modMain.py", "server.py", "kinetics.py", "processing.py", "stairs.py", "generated.py"):
        if not (BP / "createNetease" / module).is_file():
            errors.append("Missing Python entry: " + module)
    result = {"blocks": len(blocks), "items": len(items), "recipes": recipe_count, "geometries": len(geometries),
              "pngs": png_count, "json_files": len(documents), "max_state_bits": max_bits,
              "particles": particle_count, "attachables": attachable_count,
              "animation_ids": len(animations), "animation_controller_ids": len(animation_controllers),
              "render_controller_ids": len(render_controllers),
              "features": len(features), "feature_rules": len(feature_rules),
              "errors": sorted(set(errors)), "warnings": warnings, "runtime_tested": False}
    print(json.dumps(result, indent=2, ensure_ascii=True))
    (ROOT / "docs" / "validation_report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
