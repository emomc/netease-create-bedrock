"""Create item-only geometry variants for models with coplanar face conflicts."""

import argparse
import copy
import json
from pathlib import Path

from item_geometry import coplanar_overlaps, separate_coplanar_faces


ROOT = Path(__file__).resolve().parents[1]
ITEM_MODELS = (
    (
        "blocks/create/conductors/cogwheel.b.json",
        "models/blocks/conductors/gear.geo.json",
        "geometry.create_bedrock.create.cogwheel",
    ),
    (
        "blocks/create/conductors/large_cogwheel.b.json",
        "models/blocks/conductors/large_gear.geo.json",
        "geometry.create_bedrock.create.large_cogwheel",
    ),
    (
        "blocks/create/generators/water_wheel.b.json",
        "models/blocks/generators/water_wheel.geo.json",
        "geometry.create_bedrock.create.water_wheel_item",
    ),
    (
        "blocks/create/generators/large_water_wheel.b.json",
        "models/blocks/generators/large_water_wheel.geo.json",
        "geometry.create_bedrock.create.large_water_wheel_item",
    ),
)
OUTPUT = "models/blocks/netease_item_overrides.geo.json"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def create_item_geometry_overrides(bp_root=None, rp_root=None):
    bp_root = Path(bp_root) if bp_root else ROOT / "behavior_pack_uukvKIvR"
    rp_root = Path(rp_root) if rp_root else ROOT / "resource_pack_twYOSHW3"
    output_geometries = []
    report = []

    for block_path, model_path, source_id in ITEM_MODELS:
        model_data = read_json(rp_root / model_path)
        source = next(
            geometry for geometry in model_data["minecraft:geometry"]
            if geometry["description"]["identifier"] == source_id
        )
        geometry = copy.deepcopy(source)
        item_id = source_id + ".netease_item"
        geometry["description"]["identifier"] = item_id
        before_cubes = sum(len(bone.get("cubes", [])) for bone in geometry["bones"])
        before_overlaps = len(coplanar_overlaps(geometry))
        max_inset = separate_coplanar_faces(geometry)
        after_cubes = sum(len(bone.get("cubes", [])) for bone in geometry["bones"])
        if before_cubes != after_cubes or coplanar_overlaps(geometry):
            raise ValueError("Invalid item geometry generated for " + source_id)

        block_file = bp_root / block_path
        block_data = read_json(block_file)
        block = block_data["minecraft:block"]
        item_visual = block["components"]["minecraft:item_visual"]
        geometry_ref = item_visual["geometry"]
        if isinstance(geometry_ref, str):
            item_visual["geometry"] = item_id
        elif isinstance(geometry_ref, dict):
            geometry_ref["identifier"] = item_id
        else:
            raise ValueError("Unsupported item_visual geometry reference: " + block_path)
        write_json(block_file, block_data)
        output_geometries.append(geometry)
        report.append({
            "block": block["description"]["identifier"],
            "source_geometry": source_id,
            "item_geometry": item_id,
            "cubes": before_cubes,
            "overlaps_before": before_overlaps,
            "overlaps_after": 0,
            "max_inset": max_inset,
        })

    write_json(rp_root / OUTPUT, {
        "format_version": "1.12.0",
        "minecraft:geometry": output_geometries,
    })
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--behavior-pack", type=Path)
    parser.add_argument("--resource-pack", type=Path)
    args = parser.parse_args()
    report = create_item_geometry_overrides(args.behavior_pack, args.resource_pack)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
