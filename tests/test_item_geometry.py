import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from generate_item_models import ITEM_MODELS, OUTPUT, create_item_geometry_overrides
from port_upstream import components
from item_geometry import (
    coplanar_overlaps,
    model_faces,
    polygons_overlap,
    rotate,
    separate_coplanar_faces,
)


class ItemGeometryTests(unittest.TestCase):
    def test_water_wheel_world_and_item_geometries_are_separate(self):
        expected = {
            "create:water_wheel": (
                "geometry.create_bedrock.create.water_wheel_block",
                "geometry.create_bedrock.create.water_wheel_item.netease_item",
            ),
            "create:large_water_wheel": (
                "geometry.create_bedrock.create.large_water_wheel_block",
                "geometry.create_bedrock.create.large_water_wheel_item.netease_item",
            ),
        }
        for block_path, _, _ in ITEM_MODELS[2:]:
            data = json.loads((ROOT / "behavior_pack_uukvKIvR" / block_path).read_text(encoding="utf-8"))
            block = data["minecraft:block"]
            identifier = block["description"]["identifier"]
            world_geometry, item_geometry = expected[identifier]
            report = {"removed_components": {}, "collision_approximations": []}
            converted = copy.deepcopy(block["components"])
            components(converted, identifier, report)
            actual_world = converted["minecraft:geometry"]["identifier"]
            actual_item = converted["minecraft:item_visual"]["geometry"]["identifier"]
            self.assertEqual(actual_world, world_geometry)
            self.assertEqual(actual_item, item_geometry)

    def test_z_rotation_uses_bedrock_geometry_direction(self):
        rotated = rotate((1, 0, 0), {"rotation": [0, 0, 90]})
        self.assertAlmostEqual(rotated[0], 0)
        self.assertAlmostEqual(rotated[1], -1)
        self.assertAlmostEqual(rotated[2], 0)

    def test_mixed_rotation_applies_x_y_then_z(self):
        rotated = rotate((1, 2, 3), {"rotation": [90, 90, 90]})
        for actual, expected in zip(rotated, (-3, -2, -1)):
            self.assertAlmostEqual(actual, expected)

    def test_bone_parent_rotation_transforms_child_faces(self):
        geometry = {
            "bones": [
                {"name": "root", "pivot": [0, 0, 0], "rotation": [0, 0, 90]},
                {
                    "name": "child",
                    "parent": "root",
                    "cubes": [{"origin": [1, 0, 0], "size": [1, 1, 1]}],
                },
            ],
        }
        north = next(polygon for face, _, polygon in model_faces(geometry)
                     if face == (1, 0, "north"))
        rounded = {tuple(round(value, 6) for value in point) for point in north}
        self.assertEqual(rounded, {(0, -1), (0, -2), (1, -2), (1, -1)})

    def test_disjoint_polygons_do_not_overlap(self):
        left = [(0, 0), (1, 0), (1, 1), (0, 1)]
        right = [(2, 0), (3, 0), (3, 1), (2, 1)]
        self.assertFalse(polygons_overlap(left, right))

    def test_polygon_edge_contact_is_not_overlap(self):
        left = [(0, 0), (1, 0), (1, 1), (0, 1)]
        right = [(1, 0), (2, 0), (2, 1), (1, 1)]
        self.assertFalse(polygons_overlap(left, right))

    def test_face_separation_is_bounded_and_idempotent(self):
        geometry = {
            "bones": [{
                "name": "root",
                "cubes": [
                    {"origin": [0, 0, 0], "size": [2, 1, 2], "uv": [0, 0]},
                    {"origin": [0, 1, 0], "size": [2, 1, 2], "uv": [4, 0]},
                ],
            }],
        }
        before = copy.deepcopy(geometry)
        inset = separate_coplanar_faces(geometry)
        self.assertLessEqual(inset, 0.02)
        self.assertTrue(coplanar_overlaps(geometry) == [])
        self.assertNotEqual(geometry, before)
        self.assertEqual(separate_coplanar_faces(geometry), 0)
        self.assertTrue(coplanar_overlaps(geometry) == [])

    def test_generated_item_models_preserve_world_models_and_uvs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bp_root = root / "bp"
            rp_root = root / "rp"
            originals = {}
            original_blocks = {}
            for block_path, model_path, source_id in ITEM_MODELS:
                bp_file = bp_root / block_path
                rp_file = rp_root / model_path
                bp_file.parent.mkdir(parents=True, exist_ok=True)
                rp_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / "behavior_pack_uukvKIvR" / block_path, bp_file)
                shutil.copy2(ROOT / "resource_pack_twYOSHW3" / model_path, rp_file)
                originals[source_id] = json.loads(rp_file.read_text(encoding="utf-8"))
                original_blocks[block_path] = json.loads(bp_file.read_text(encoding="utf-8"))

            report = create_item_geometry_overrides(bp_root, rp_root)
            self.assertEqual(len(report), 4)
            self.assertTrue(all(item["overlaps_after"] == 0 for item in report))

            generated_path = rp_root / OUTPUT
            first_output = generated_path.read_bytes()
            create_item_geometry_overrides(bp_root, rp_root)
            self.assertEqual(generated_path.read_bytes(), first_output)

            generated = json.loads(first_output)["minecraft:geometry"]
            generated_by_id = {
                geometry["description"]["identifier"]: geometry
                for geometry in generated
            }
            for block_path, model_path, source_id in ITEM_MODELS:
                model = json.loads((rp_root / model_path).read_text(encoding="utf-8"))
                source = next(
                    geo for geo in model["minecraft:geometry"]
                    if geo["description"]["identifier"] == source_id
                )
                original = next(
                    geo for geo in originals[source_id]["minecraft:geometry"]
                    if geo["description"]["identifier"] == source_id
                )
                self.assertEqual(source, original)

                block = json.loads((bp_root / block_path).read_text(encoding="utf-8"))["minecraft:block"]
                original_block = original_blocks[block_path]["minecraft:block"]
                expected_world_geometry = original_block["components"]["minecraft:geometry"]
                if source_id == "geometry.create_bedrock.create.water_wheel_item":
                    expected_world_geometry = {
                        "identifier": "geometry.create_bedrock.create.water_wheel_block"
                    }
                elif source_id == "geometry.create_bedrock.create.large_water_wheel_item":
                    expected_world_geometry = {
                        "identifier": "geometry.create_bedrock.create.large_water_wheel_block"
                    }
                self.assertEqual(block["components"]["minecraft:geometry"],
                                 expected_world_geometry)
                self.assertEqual(block.get("permutations"), original_block.get("permutations"))
                item_id = block["components"]["minecraft:item_visual"]["geometry"]["identifier"]
                self.assertEqual(item_id, source_id + ".netease_item")
                expected_visual = copy.deepcopy(
                    original_block["components"]["minecraft:item_visual"])
                expected_visual["geometry"]["identifier"] = item_id
                self.assertEqual(block["components"]["minecraft:item_visual"], expected_visual)
                variant = generated_by_id[item_id]
                self.assertEqual(coplanar_overlaps(variant), [])
                self.assertEqual(variant["description"]["texture_width"],
                                 original["description"]["texture_width"])
                self.assertEqual(len(variant["bones"]), len(original["bones"]))

                for original_bone, item_bone in zip(original["bones"], variant["bones"]):
                    self.assertEqual(
                        {key: value for key, value in original_bone.items() if key != "cubes"},
                        {key: value for key, value in item_bone.items() if key != "cubes"},
                    )
                    self.assertEqual(len(original_bone.get("cubes", [])),
                                     len(item_bone.get("cubes", [])))
                    for original_cube, item_cube in zip(
                            original_bone.get("cubes", []), item_bone.get("cubes", [])):
                        self.assertEqual(original_cube.get("uv"), item_cube.get("uv"))
                        self.assertEqual(original_cube.get("rotation"), item_cube.get("rotation"))
                        for key in original_cube.keys() - {"origin", "size"}:
                            self.assertEqual(original_cube[key], item_cube[key])
                        for key in ("origin", "size"):
                            if key not in original_cube:
                                self.assertNotIn(key, item_cube)
                                continue
                            self.assertEqual(len(original_cube[key]), len(item_cube[key]))
                            for before, after in zip(original_cube[key], item_cube[key]):
                                self.assertLessEqual(abs(before - after), 0.02)


if __name__ == "__main__":
    unittest.main()
