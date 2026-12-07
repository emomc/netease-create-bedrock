import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "behavior_pack_uukvKIvR"))
from createNetease.kinetics import connection, solve
from createNetease.processing import consume_ingredients, mixer_recipe, new_item, required_ticks, single_recipe


def node(name, rpm=0, facing="north", powered=False, **states):
    return {"name": "create:" + name, "source_rpm": rpm, "powered": powered,
            "states": {"create:facing_direction": facing, "minecraft:block_face": facing, **states}}


def key(x, y=0, z=0, dimension=0):
    return (dimension, (x, y, z))


class KineticsTests(unittest.TestCase):
    def line(self, powered=False, middle="shaft"):
        return {key(0, z=0): node("creative_motor", 16, "south"),
                key(0, z=-1): node(middle, facing="north", powered=powered),
                key(0, z=-2): node("shaft")}

    def test_straight_shaft(self):
        result = solve(self.line())
        self.assertEqual(result[key(0, z=-2)]["rpm"], 16)

    def test_source_removed_stops_whole_line(self):
        nodes = self.line()
        nodes.pop(key(0))
        self.assertTrue(all(v["rpm"] == 0 for v in solve(nodes).values()))

    def test_wrong_axis_does_not_connect(self):
        nodes = self.line()
        nodes[key(0, z=-1)] = node("shaft", facing="east")
        self.assertEqual(solve(nodes)[key(0, z=-2)]["rpm"], 0)

    def test_dimensions_are_isolated(self):
        nodes = self.line()
        nodes[key(0, z=-2, dimension=1)] = nodes.pop(key(0, z=-2))
        self.assertEqual(solve(nodes)[key(0, z=-2, dimension=1)]["rpm"], 0)

    def test_clutch_splits_network(self):
        self.assertEqual(solve(self.line(True, "clutch"))[key(0, z=-2)]["rpm"], 0)
        self.assertNotEqual(solve(self.line(False, "clutch"))[key(0, z=-2)]["rpm"], 0)

    def test_gearshift_reverses(self):
        off = solve(self.line(False, "gearshift"))[key(0, z=-2)]["rpm"]
        on = solve(self.line(True, "gearshift"))[key(0, z=-2)]["rpm"]
        self.assertEqual(on, -off)
        self.assertNotEqual(off, 0)

    def test_large_to_small_ratio(self):
        a = {"type": "large_cogwheel", "sense": "invert", "ratios": {"cogwheel": 2}}
        b = {"type": "cogwheel", "sense": "invert", "ratios": {"large_cogwheel": 0.5}}
        self.assertEqual(connection(a, b, node("large_cogwheel"), node("cogwheel")), -2)
        self.assertEqual(connection(b, a, node("cogwheel"), node("large_cogwheel")), -0.5)

    def test_adjacent_cogs_reverse(self):
        nodes = {key(0): node("creative_motor", 16, "south"),
                 key(0, z=-1): node("cogwheel"), key(1, z=-1): node("cogwheel")}
        result = solve(nodes)
        self.assertEqual(result[key(1, z=-1)]["rpm"], -16)

    def test_diagonal_large_cog_doubles_speed(self):
        nodes = {key(0): node("creative_motor", 16, "south"),
                 key(0, z=-1): node("large_cogwheel"), key(1, y=1, z=-1): node("cogwheel")}
        result = solve(nodes)
        self.assertEqual(result[key(1, y=1, z=-1)]["rpm"], -32)

    def test_conflicting_generators_stop(self):
        nodes = self.line()
        nodes[key(0, z=-3)] = node("creative_motor", -32, "north")
        self.assertTrue(all(v["status"] == "conflict" for v in solve(nodes).values()))

    def test_capacity_stalls_consumer(self):
        nodes = {key(0): node("hand_crank", 32, "north"),
                 key(0, z=1): node("mechanical_press", **{"minecraft:cardinal_direction": "north"}),
                 key(0, z=2): node("shaft"),
                 key(0, z=3): node("mechanical_press", **{"minecraft:cardinal_direction": "north"})}
        result = solve(nodes)
        self.assertEqual(result[key(0)]["status"], "overstressed")

    def test_overspeed_stops(self):
        nodes = {key(0): node("creative_motor", 256, "south"),
                 key(0, z=-1): node("large_cogwheel"), key(1, y=1, z=-1): node("cogwheel")}
        self.assertEqual(solve(nodes)[key(0)]["status"], "overspeed")


class ProcessingTests(unittest.TestCase):
    def test_press_iron_sheet(self):
        self.assertEqual(single_recipe("create:mechanical_press", new_item("minecraft:iron_ingot"))["output"][0]["item"],
                         "create:iron_sheet")

    def test_unknown_item_not_consumed(self):
        self.assertIsNone(single_recipe("create:millstone", new_item("minecraft:diamond_sword")))

    def test_wheat_recipe_retains_bonus(self):
        recipe = single_recipe("create:millstone", new_item("minecraft:wheat"))
        self.assertTrue(any(output.get("chance", 1) < 1 for output in recipe["output"]))

    def test_brass_requires_heat(self):
        items = [new_item("minecraft:copper_ingot"), new_item("create:zinc_ingot")]
        self.assertIsNone(mixer_recipe(items))
        self.assertEqual(mixer_recipe(items, True)["output"]["id"], "create:brass_ingot")

    def test_recipe_count_across_slots(self):
        items = [new_item("minecraft:redstone", 2), new_item("minecraft:redstone", 2), new_item("minecraft:quartz")]
        recipe = mixer_recipe(items)
        self.assertEqual(recipe["output"]["id"], "create:rose_quartz")
        self.assertEqual(consume_ingredients(items, recipe["input"]), [])
        self.assertEqual(items[0]["count"], 2)

    def test_ingredient_consumption_preserves_metadata(self):
        item = dict(new_item("minecraft:wheat", 4), extraId="abc")
        self.assertEqual(consume_ingredients([item], {"minecraft:wheat": 1})[0]["extraId"], "abc")
        self.assertEqual(item["count"], 4)

    def test_missing_input_rejected(self):
        with self.assertRaises(ValueError):
            consume_ingredients([], {"minecraft:iron_ingot": 1})

    def test_power_loss_pauses_time(self):
        self.assertIsNone(required_ticks(0, 100))
        self.assertEqual(required_ticks(16, 100), 101)
        self.assertEqual(required_ticks(32, 100), 51)


if __name__ == "__main__":
    unittest.main()
