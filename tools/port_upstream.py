"""Reproducible, non-destructive conversion of the pinned Bedrock source."""

import argparse
import copy
import json
import os
from pathlib import Path
import pprint
import shutil
import subprocess

import json5
from compatibility import convert_feature, fix_stair_traits, registered_states
from generate_item_models import create_item_geometry_overrides

ROOT = Path(__file__).resolve().parents[1]
BP = ROOT / "behavior_pack_uukvKIvR"
RP = ROOT / "resource_pack_twYOSHW3"
BASELINE = (1, 21, 120)
VERSION = [0, 1, 4]
COMMIT = "bfb1d3a19d1d7059f4b2666f85f0a193289bd7d3"
REMOVED = {
    "minecraft:tick", "minecraft:precipitation_interactions", "minecraft:support",
    "minecraft:connection_rule", "minecraft:redstone_consumer",
    "minecraft:redstone_producer", "minecraft:redstone_conductivity",
}
TOOLS = {"create:wrench", "create:potato_cannon"}
ANIMATED = {"create:shaft": ("rpm", 2), "create:cogwheel": ("rpm", 2),
            "create:large_cogwheel": ("shaft_rotation", 2),
            "create:hand_crank": ("facing_rotation", 2), "create:creative_motor": ("rpm", 2)}


def read(path):
    # Upstream animation tables repeat some keys; match its last-key-wins semantics.
    text = path.read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except ValueError:
        return json5.loads(text)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def rename_states(obj):
    if isinstance(obj, str):
        return obj.replace("minecraft:facing_direction", "create:facing_direction")
    if isinstance(obj, list):
        return [rename_states(v) for v in obj]
    if isinstance(obj, dict):
        return {rename_states(k): rename_states(v) for k, v in obj.items()}
    return obj


def components(data, identifier, report):
    for key in list(data):
        if key.startswith("create:") or key in REMOVED:
            report["removed_components"].setdefault(identifier, []).append(key)
            del data[key]
    mining = data.get("minecraft:destructible_by_mining")
    if isinstance(mining, dict):
        mining.pop("item_specific_speeds", None)
    color = data.get("minecraft:map_color")
    if isinstance(color, list):
        data["minecraft:map_color"] = "#" + "".join("%02X" % v for v in color[:3])
    for key in ("minecraft:collision_box", "minecraft:selection_box"):
        boxes = data.get(key)
        if isinstance(boxes, list):
            lower = [min(b["origin"][i] for b in boxes) for i in range(3)]
            upper = [max(b["origin"][i] + b["size"][i] for b in boxes) for i in range(3)]
            data[key] = {"origin": lower, "size": [upper[i] - lower[i] for i in range(3)]}
            report["collision_approximations"].append(identifier)
    # The upstream creates separate entities for these invisible world parts.
    visual = data.get("minecraft:item_visual", {})
    materials = data.get("minecraft:material_instances", {})
    for name, material in materials.items():
        if not isinstance(material, dict):
            continue
        if material.get("texture") == "create:invisible":
            replacement = visual.get("material_instances", {}).get(name)
            replacement = replacement or visual.get("material_instances", {}).get("*")
            if replacement:
                material.update(replacement)
            elif identifier == "create:mechanical_belt":
                material["texture"] = "create:mechanical_belt"
    # Keep the upstream world geometry separate from item_visual geometry.
    # Water-wheel item variants are generated later by generate_item_models.py;
    # using them here makes placed wheels render at inventory scale.
    geometry = data.get("minecraft:geometry")
    if isinstance(geometry, dict):
        for bone in ("rpm", "rpm2", "facing_rotation"):
            if geometry.get("bone_visibility", {}).get(bone) is False:
                geometry["bone_visibility"][bone] = True
    return data


def convert_block(data, report):
    data = rename_states(data)
    data["format_version"] = "1.21.120"
    block = data["minecraft:block"]
    desc = block["description"]
    identifier = desc["identifier"]
    if fix_stair_traits(block):
        report.setdefault("scripted_stairs", []).append(identifier)
    states = desc.setdefault("states", {})
    for name, values in list(states.items()):
        if isinstance(values, dict) and "values" in values:
            bounds = values["values"]
            states[name] = list(range(bounds["min"], bounds["max"] + 1))
    direction = desc.get("traits", {}).get("minecraft:placement_direction", {})
    if "create:facing_direction" in direction.get("enabled_states", []):
        report["six_way_blocks"][identifier] = direction.get("y_rotation_offset", 0)
        states["create:facing_direction"] = ["south", "north", "east", "west", "up", "down"]
        direction["enabled_states"].remove("create:facing_direction")
        if not direction["enabled_states"]:
            del desc["traits"]["minecraft:placement_direction"]
    if not desc.get("traits"):
        desc.pop("traits", None)
    c = components(block["components"], identifier, report)
    if identifier in ("create:clutch", "create:gearshift", "create:rose_quartz_lamp"):
        c["netease:redstone"] = {"type": "consumer"}
    kinetic = identifier in report["kinetic_ids"]
    for permutation in block.get("permutations", []):
        components(permutation["components"], identifier, report)
    block["permutations"] = [p for p in block.get("permutations", []) if p["components"]]
    if not block["permutations"]:
        block.pop("permutations", None)
    if identifier in TOOLS or identifier.endswith("_placeholder"):
        desc.pop("menu_category", None)
    # Only functional blocks tick. Decoration does not become a ticking tile entity.
    runtime = kinetic or identifier in {"create:basin", "create:depot", "create:blaze_burner"}
    if runtime:
        c["netease:block_entity"] = {"tick": True, "movable": False}
        c["netease:listen_block_remove"] = {"value": True}
        c["netease:neighborchanged_sendto_script"] = {"value": True}
    if kinetic:
        states.setdefault("create:is_spinning", [False, True])
    if identifier in ANIMATED:
        states["create:rotation_phase"] = list(range(4))
    if not states:
        desc.pop("states", None)
    bits = sum((len(v) - 1).bit_length() for v in registered_states(block).values())
    if bits > 16 or any(len(v) > 16 for v in states.values()):
        raise ValueError("State budget exceeded: " + identifier)
    report["max_state_bits"] = max(report["max_state_bits"], bits)
    return data


def create_rotation_frames():
    geometries = {}
    for path in (RP / "models").rglob("*.json"):
        for geometry in json.loads(path.read_text(encoding="utf-8")).get("minecraft:geometry", []):
            geometries[geometry["description"]["identifier"]] = geometry
    variants = []
    for path in (BP / "blocks").rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        block = data["minecraft:block"]
        identifier = block["description"]["identifier"]
        if identifier not in ANIMATED:
            continue
        original = block["components"]["minecraft:geometry"]
        definition = {"identifier": original} if isinstance(original, str) else original
        geometry = geometries[definition["identifier"]]
        bone_name, axis = ANIMATED[identifier]
        if not any(b["name"] == bone_name for b in geometry["bones"]):
            del block["description"]["states"]["create:rotation_phase"]
            write(path, data)
            continue
        for phase in range(4):
            variant = copy.deepcopy(geometry)
            geom_id = definition["identifier"] + ".netease_phase_%d" % phase
            variant["description"]["identifier"] = geom_id
            for bone in variant["bones"]:
                if bone["name"] == bone_name:
                    rotation = bone.setdefault("rotation", [0, 0, 0])
                    rotation[axis] += phase * 22.5
            variants.append(variant)
            geo = dict(definition, identifier=geom_id)
            block.setdefault("permutations", []).append({
                "condition": "q.block_state('create:rotation_phase') == %d" % phase,
                "components": {"minecraft:geometry": geo}})
        write(path, data)
    write(RP / "models" / "blocks" / "netease_rotation_frames.geo.json",
          {"format_version": "1.12.0", "minecraft:geometry": variants})


def close_asset_references(report):
    geometries = {}
    for path in sorted((RP / "models").rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "minecraft:geometry" not in data:
            continue
        for geo in data["minecraft:geometry"]:
            identifier = geo["description"]["identifier"]
            if identifier in geometries:
                # Only the block version is used by this port; preserve the entity asset under a unique name.
                if identifier == "geometry.create_bedrock.create.mechanical_belt" and "entity" in path.parts:
                    identifier += ".upstream_entity"
                    geo["description"]["identifier"] = identifier
                else:
                    raise ValueError("Duplicate geometry: " + identifier)
            geometries[identifier] = geo
        write(path, data)
    for path in (BP / "blocks").rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        block = data["minecraft:block"]
        def fix(c):
            geo = c.get("minecraft:geometry")
            if not isinstance(geo, dict) or geo["identifier"] not in geometries:
                return
            names = {b["name"] for b in geometries[geo["identifier"]]["bones"]}
            visibility = geo.get("bone_visibility", {})
            for bone in list(visibility):
                if bone in names:
                    continue
                corrected = next((n for n in names if n.lower() == bone.lower()), None)
                value = visibility.pop(bone)
                if corrected:
                    visibility[corrected] = value
                else:
                    report.setdefault("removed_stale_bone_refs", []).append(block["description"]["identifier"] + ":" + bone)
        fix(block["components"])
        for perm in block.get("permutations", []):
            fix(perm["components"])
        write(path, data)
    vanilla = Path(r"D:\MCStudioDownload\MCX64Editor\Game\data\resource_packs\vanilla")
    atlas_path = RP / "textures" / "terrain_texture.json"
    atlas = json.loads(atlas_path.read_text(encoding="utf-8"))
    vanilla_atlas = read(vanilla / "textures" / "terrain_texture.json")["texture_data"]
    report["bundled_vanilla_textures"] = []
    for name, entry in atlas["texture_data"].items():
        texture = entry["textures"]
        if not isinstance(texture, str) or any((RP / (texture + ext)).is_file() for ext in (".png", ".tga", ".jpg")):
            continue
        candidate = texture
        if not (vanilla / (candidate + ".png")).is_file():
            basename = texture.rsplit("/", 1)[-1]
            basename = {"packed_ice": "ice_packed"}.get(basename, basename)
            ref = vanilla_atlas.get(basename, {}).get("textures")
            if isinstance(ref, list):
                ref = ref[0]
            if isinstance(ref, str):
                candidate = ref
        source = vanilla / (candidate + ".png")
        if not source.is_file():
            raise ValueError("Cannot resolve vanilla texture: " + texture)
        dest = "textures/create/netease_vanilla/" + source.stem
        target = RP / (dest + ".png")
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(source, target)
        entry["textures"] = dest
        report["bundled_vanilla_textures"].append({"key": name, "source": str(source), "target": dest})
    write(atlas_path, atlas)
    report["bundled_auxiliary_textures"] = []
    copied = {}
    for folder, root_name in (("particles", "particle_effect"), ("attachables", "minecraft:attachable")):
        for path in sorted((RP / folder).rglob("*.json")):
            data = read(path)
            description = data[root_name]["description"]
            texture_refs = (description["basic_render_parameters"] if folder == "particles"
                            else description.get("textures", {}))
            for name, texture in list(texture_refs.items()):
                if folder == "particles" and name != "texture":
                    continue
                if any((RP / (texture + ext)).is_file() for ext in (".png", ".tga", ".jpg")):
                    continue
                source = vanilla / (texture + ".png")
                if not source.is_file():
                    raise ValueError("Cannot resolve auxiliary texture: " + texture)
                dest = copied.get(texture)
                if not dest:
                    dest = "textures/create/netease_vanilla/" + texture.replace("/", "_")
                    shutil.copy2(source, RP / (dest + ".png"))
                    copied[texture] = dest
                    report["bundled_auxiliary_textures"].append({"source": str(source), "target": dest})
                texture_refs[name] = dest
            write(path, data)


def add_netease_groups():
    groups = {}
    assigned = set()
    for folder in ("blocks", "items"):
        for path in (BP / folder).rglob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            desc = data["minecraft:" + folder[:-1]]["description"]
            menu = desc.get("menu_category")
            identifier = desc["identifier"]
            if not menu or menu.get("category") == "none":
                continue
            if identifier in assigned:
                menu.pop("group", None)
                write(path, data)
                continue
            assigned.add(identifier)
            group = menu.get("group") or ("create:itemGroup.name.kinetics" if identifier in DATA_KINETICS else
                                          "create:itemGroup.name.materials" if folder == "items" else
                                          "create:itemGroup.name.building")
            menu["group"] = group
            if identifier not in groups.setdefault(group, []):
                groups[group].append(identifier)
            write(path, data)
    write(BP / "netease_group" / "group_config.json", {"groups": [
        {"group_name": k, "icon": v[0], "list": sorted(v)} for k, v in sorted(groups.items()) if len(v) >= 2]})
    for language, labels in {
        "zh_CN": ["动力传动", "材料与工具", "建筑方块"],
        "en_US": ["Kinetics", "Materials and Tools", "Building Blocks"],
    }.items():
        lang = RP / "texts" / (language + ".lang")
        with lang.open("a", encoding="utf-8") as stream:
            stream.write("\n" + "\n".join("create:itemGroup.name.%s=%s" % (name, label) for name, label in
                                         zip(("kinetics", "materials", "building"), labels)) + "\n")


def convert_item(data, report):
    data["format_version"] = "1.21.120"
    item = data["minecraft:item"]
    identifier = item["description"]["identifier"]
    c = item["components"]
    for key in list(c):
        if key.startswith("create:"):
            report["removed_components"].setdefault(identifier, []).append(key)
            del c[key]
    if identifier in TOOLS or identifier == "create:mechanical_belt":
        c.pop("minecraft:block_placer", None)
    placer = c.get("minecraft:block_placer")
    if placer:
        placer.pop("replace_block_item", None)
    return data


def main():
    global DATA_KINETICS
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--acorn", required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if actual != COMMIT:
        raise ValueError("Source commit differs from pinned revision: " + actual)
    runtime_manifest = Path(r"D:\MCStudioDownload\MCX64Editor\Game\data\behavior_packs\vanilla\manifest.json")
    runtime = read(runtime_manifest)["header"]["min_engine_version"]
    if tuple(runtime) < BASELINE:
        raise ValueError("Editor runtime is below 1.21.120; conversion aborted")
    env = dict(os.environ, CREATE_ACORN=args.acorn)
    extracted = json.loads(subprocess.check_output(
        ["node", str(ROOT / "tools" / "extract_upstream.cjs"), str(source)], env=env, text=True))
    DATA_KINETICS = set(extracted["rpm"])
    report = {"source": "https://github.com/johnesecat/Create-Mod-Bedrock", "commit": COMMIT,
              "baseline": list(BASELINE), "runtime_evidence": str(runtime_manifest),
              "license": "No explicit license found; public redistribution needs authorization",
              "kinetic_ids": sorted(extracted["rpm"]), "six_way_blocks": {},
              "removed_components": {}, "collision_approximations": [], "max_state_bits": 0,
              "counts": {}, "skipped_recipes": []}
    sb, sr = source / "Create (BE)", source / "Create (RE)"
    block_ids, item_ids = set(), set()
    for folder, converter, registry in (("blocks", convert_block, block_ids), ("items", convert_item, item_ids)):
        for path in sorted((sb / folder).rglob("*.json")):
            converted = converter(read(path), report)
            registry.add(converted["minecraft:" + folder[:-1]]["description"]["identifier"])
            write(BP / path.relative_to(sb), converted)
        report["counts"][folder] = len(registry)
    # Keep visual assets intact; upstream UI and JS are not part of the NetEase runtime.
    for folder in ("models", "textures", "animations", "animation_controllers", "attachables",
                   "render_controllers", "materials", "sounds", "particles", "block_culling", "texts"):
        for path in sorted((sr / folder).rglob("*")):
            if not path.is_file():
                continue
            target = RP / path.relative_to(sr)
            target.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".json":
                data = read(path)
                version = data.get("format_version") if isinstance(data, dict) else None
                if isinstance(version, str) and tuple(map(int, version.split("."))) > BASELINE:
                    data["format_version"] = "1.21.110" if "minecraft:geometry" in data else "1.10.0"
                write(target, data)
            else:
                shutil.copy2(path, target)
    sounds = read(sr / "blocks.json")
    sounds["format_version"] = [1, 1, 0]
    write(RP / "blocks.json", sounds)
    close_asset_references(report)
    create_rotation_frames()
    create_item_geometry_overrides(BP, RP)
    add_netease_groups()
    for folder in ("loot_tables", "features", "feature_rules"):
        for path in (sb / folder).rglob("*.json"):
            if folder == "loot_tables":
                write(BP / path.relative_to(sb), read(path))
            else:
                write(BP / ("netease_" + folder) / path.name, convert_feature(read(path)))
    recipe_count = 0
    for path in sorted((sb / "recipes").rglob("*.json")):
        data = read(path)
        refs = []
        def collect(obj):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if k == "item" and isinstance(v, str) and v.startswith("create:"):
                        refs.append(v)
                    collect(v)
            elif isinstance(obj, list):
                for v in obj:
                    collect(v)
        collect(data)
        missing = set(refs) - block_ids - item_ids
        if missing:
            report["skipped_recipes"].append({"path": str(path.relative_to(sb)), "missing": sorted(missing)})
            continue
        data["format_version"] = "1.20.10"
        for key, recipe in data.items():
            if key.startswith("minecraft:recipe_"):
                recipe["unlock"] = {"context": "AlwaysUnlocked"}
        write(BP / path.relative_to(sb), data)
        recipe_count += 1
    report["counts"]["recipes"] = recipe_count
    for pack, src in ((BP, sb), (RP, sr)):
        manifest = json.loads((pack / "manifest.json").read_text(encoding="utf-8-sig"))
        manifest["header"].update(version=VERSION, min_engine_version=list(BASELINE),
                                  name="Create Bedrock - NetEase " + ("Behavior" if pack == BP else "Resources"),
                                  description="NetEase development port. Original assets: Vatonage / Create-Mod-Bedrock.")
        for module in manifest["modules"]:
            module["version"] = VERSION
        manifest["metadata"] = {"authors": ["Vatonage", "Create-Mod-Bedrock contributors"], "product_type": "addon"}
        if pack == BP:
            rp_id = json.loads((RP / "manifest.json").read_text(encoding="utf-8-sig"))["header"]["uuid"]
            manifest["dependencies"] = [{"uuid": rp_id, "version": VERSION}]
        write(pack / "manifest.json", manifest)
        shutil.copy2(src / "pack_icon.png", pack / "pack_icon.png")
    (BP / "entities").mkdir(exist_ok=True)
    data = rename_states(extracted)
    data["six_way_blocks"] = report["six_way_blocks"]
    generated = BP / "createNetease" / "generated.py"
    generated.parent.mkdir(exist_ok=True)
    generated.write_text('# Generated by tools/port_upstream.py; do not edit.\nDATA = ' +
                         pprint.pformat(data, width=110, sort_dicts=True) + "\n", encoding="ascii")
    studio = json.loads((ROOT / "studio.json").read_text(encoding="utf-8-sig"))
    studio["CodeEnable"] = True
    write(ROOT / "studio.json", studio)
    write(ROOT / "docs" / "migration_report.json", report)
    print(json.dumps({"counts": report["counts"], "max_state_bits": report["max_state_bits"],
                      "skipped_recipes": report["skipped_recipes"]}, indent=2))


if __name__ == "__main__":
    main()
