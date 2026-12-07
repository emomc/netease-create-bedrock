import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "behavior_pack_uukvKIvR"))
from compatibility import convert_feature, fix_recipe_unlock, fix_stair_traits, registered_states, state_references, valid_unlock
from createNetease.stairs import LEFT, OPPOSITE, corner_shape, stair_state


class CompatibilityTests(unittest.TestCase):
    def test_context_unlock_must_be_object_not_ingredient_array(self):
        self.assertFalse(valid_unlock([{"context": "AlwaysUnlocked"}]))
        self.assertTrue(valid_unlock({"context": "AlwaysUnlocked"}))

    def test_ingredient_unlock_uses_array(self):
        self.assertTrue(valid_unlock([{"item": "minecraft:iron_ingot"}]))
        self.assertTrue(valid_unlock([{"tag": "minecraft:planks"}]))
        self.assertFalse(valid_unlock([{}]))
        self.assertFalse(valid_unlock({"item": "minecraft:iron_ingot"}))

    def test_unlock_repair_preserves_always_unlocked(self):
        recipe = {"unlock": [{"context": "AlwaysUnlocked"}], "result": {"item": "create:shaft"}}
        self.assertTrue(fix_recipe_unlock(recipe))
        self.assertEqual(recipe["unlock"], {"context": "AlwaysUnlocked"})
        self.assertFalse(fix_recipe_unlock(recipe))
        self.assertEqual(recipe["result"], {"item": "create:shaft"})

    def test_valid_material_unlock_is_not_overwritten(self):
        recipe = {"unlock": [{"item": "minecraft:iron_ingot"}]}
        before = copy.deepcopy(recipe)
        self.assertFalse(fix_recipe_unlock(recipe))
        self.assertEqual(recipe, before)

    def test_stair_traits_become_scripted_state(self):
        path = ROOT / "behavior_pack_uukvKIvR" / "blocks/create/construction/dripstone/cut_dripstone_stairs.b.json"
        block = json.loads(path.read_text(encoding="utf-8"))["minecraft:block"]
        block["description"]["traits"]["minecraft:placement_direction"] = {
            "enabled_states": ["minecraft:cardinal_direction", "minecraft:corner_and_cardinal_direction"],
            "blocks_to_corner_with": [{"tags": "q.any_tag('minecraft:cornerable_stairs')"}]}
        block["description"]["traits"]["minecraft:connection"] = {"enabled_states": ["minecraft:cardinal_connections"]}
        block["description"].get("states", {}).pop("create:corner", None)
        block["components"]["minecraft:geometry"]["bone_visibility"]["bottom_nw"] = "q.block_state('minecraft:corner') == 'none'"
        self.assertIn("minecraft:corner", set(state_references(block)) - set(registered_states(block)))
        self.assertTrue(fix_stair_traits(block))
        self.assertNotIn("minecraft:connection", block["description"]["traits"])
        self.assertEqual(block["description"]["traits"]["minecraft:placement_direction"],
                         {"enabled_states": ["minecraft:cardinal_direction"]})
        self.assertEqual(set(state_references(block)) - set(registered_states(block)), set())
        self.assertFalse(fix_stair_traits(block))

    def test_placement_traits_count_toward_state_budget(self):
        block = {"description": {"states": {"create:corner": list(range(5))}, "traits": {
            "minecraft:placement_direction": {"enabled_states": ["minecraft:cardinal_direction"]},
            "minecraft:placement_position": {"enabled_states": ["minecraft:vertical_half"]}}}}
        self.assertEqual(sum((len(v) - 1).bit_length() for v in registered_states(block).values()), 6)

    def test_feature_version_and_block_descriptors(self):
        data = {"format_version": "1.13.0", "minecraft:ore_feature": {"description": {"identifier": "create:test"},
                "replace_rules": [{"places_block": "create:zinc_ore", "may_replace": ["minecraft:stone", {"name": "minecraft:deepslate"}]}]}}
        before = copy.deepcopy(data)
        fixed = convert_feature(data)
        self.assertEqual(data, before)
        self.assertEqual(fixed["format_version"], "1.14.0")
        self.assertEqual(fixed["minecraft:ore_feature"]["replace_rules"][0]["may_replace"],
                         [{"name": "minecraft:stone"}, {"name": "minecraft:deepslate"}])
        self.assertEqual(convert_feature(fixed), fixed)


class StairTests(unittest.TestCase):
    def test_all_directions_and_halves_keep_left_right(self):
        for direction in LEFT:
            for half in ("top", "bottom"):
                for adjacent, side in ((LEFT[direction], "left"), (OPPOSITE[LEFT[direction]], "right")):
                    for position, kind in ((direction, "outer"), (OPPOSITE[direction], "inner")):
                        with self.subTest(direction=direction, half=half, corner=kind + "_" + side):
                            neighbors = {position: (adjacent, half)}
                            self.assertEqual(corner_shape(direction, half, neighbors.get), kind + "_" + side)

    def test_opposite_half_does_not_corner(self):
        self.assertEqual(corner_shape("north", "bottom", {"north": ("west", "top")}.get), "none")

    def test_outer_corner_takes_priority(self):
        neighbors = {"north": ("west", "bottom"), "south": ("east", "bottom")}
        self.assertEqual(corner_shape("north", "bottom", neighbors.get), "outer_left")

    def test_same_facing_side_blocks_outer_corner(self):
        neighbors = {"north": ("west", "bottom"), "east": ("north", "bottom")}
        self.assertEqual(corner_shape("north", "bottom", neighbors.get), "none")

    def test_same_facing_side_blocks_inner_corner(self):
        neighbors = {"south": ("west", "bottom"), "west": ("north", "bottom")}
        self.assertEqual(corner_shape("north", "bottom", neighbors.get), "none")

    def test_legacy_vanilla_stair_states(self):
        for aux, direction in enumerate(("east", "west", "south", "north")):
            self.assertEqual(stair_state("minecraft:stone_stairs", {"weirdo_direction": aux, "upside_down_bit": True}),
                             (direction, "top"))
        self.assertIsNone(stair_state("minecraft:stone", {"weirdo_direction": 0}))


if __name__ == "__main__":
    unittest.main()
