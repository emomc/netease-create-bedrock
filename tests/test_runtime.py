"""Contract tests for the server adapter using a small fake Mod Python SDK."""

import copy
import importlib
import json
from pathlib import Path
import sys
import types
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "behavior_pack_uukvKIvR"))


class FakeWorld:
    def __init__(self):
        self.blocks = {}
        self.states = {}
        self.tiles = {}
        self.entities = {}
        self.held = {}
        self.power = {}
        self.drops = []
        self.fail_drop = False
        self.fail_destroy = False
        self.fail_held = False
        self.fail_block = None
        self.fail_state = None
        self.motions = {}
        self.messages = []

    def put(self, pos, name, dimension=0, states=None):
        key = (dimension, pos)
        self.blocks[key] = name
        self.tiles[key] = {}
        self.states[key] = states or {"create:is_spinning": False}

    def GetBlockNew(self, pos, dimension):
        return {"name": self.blocks.get((dimension, pos), "minecraft:air"), "aux": 0}

    def GetBlockStates(self, pos, dimension):
        return dict(self.states.get((dimension, pos), {}))

    def SetBlockNew(self, pos, block, unused, dimension, flag, updateNeighbors=False):
        if pos == self.fail_block and block["name"] == "create:mechanical_belt":
            return False
        key = (dimension, pos)
        self.blocks[key] = block["name"]
        self.tiles[key] = {}
        self.states[key] = ({"minecraft:block_face": "north", "create:slope": "horizontal",
                             "create:part": "middle", "create:is_spinning": False}
                            if block["name"] == "create:mechanical_belt" else {})
        return True

    def SetBlockStates(self, pos, states, dimension):
        if pos == self.fail_state and self.blocks.get((dimension, pos)) == "create:mechanical_belt":
            return False
        self.states[(dimension, pos)] = dict(states)
        return True

    def GetBlockEntityData(self, dimension, pos):
        if (dimension, pos) not in self.tiles:
            return None
        world = self
        key = (dimension, pos)

        class Tile:
            def __getitem__(self, field):
                return world.tiles[key].get(field)

            def __setitem__(self, field, value):
                world.tiles[key][field] = value

        return Tile()

    def GetStrength(self, pos, dimension):
        return self.power.get((dimension, pos), 0)

    def GetPlayerGameType(self, player):
        return 1

    def GetEntitiesInSquareArea(self, unused, start, end, dimension):
        return [entity for entity, data in self.entities.items()
                if data["dimension"] == dimension and all(start[i] <= data["pos"][i] < end[i] for i in range(3))]

    def GetDroppedItem(self, entity, user_data):
        return copy.deepcopy(self.entities[entity]["item"])

    def NotifyOneMessage(self, player, text):
        self.messages.append((player, text))


class FakeFactory:
    def __init__(self, world):
        self.world = world

    def __getattr__(self, name):
        if name in ("CreateBlockInfo", "CreateBlockState", "CreateBlockEntityData", "CreateGame", "CreateRedStone", "CreateMsg"):
            return lambda entity: self.world
        raise AttributeError(name)

    def CreateItem(self, entity):
        if entity == "level":
            return self.world
        world = self.world

        class PlayerItem:
            def GetPlayerItem(self, *unused):
                return copy.deepcopy(world.held.get(entity))

            def SpawnItemToPlayerCarried(self, item, player):
                if world.fail_held:
                    return False
                world.held[player] = copy.deepcopy(item)
                return True

        return PlayerItem()

    def CreateEngineType(self, entity):
        return types.SimpleNamespace(GetEngineTypeStr=lambda: "minecraft:item")

    def CreateActorMotion(self, entity):
        return types.SimpleNamespace(SetMotion=lambda motion: self.world.motions.update({entity: motion}))


class FakeSystem:
    def __init__(self, namespace, name):
        self.listeners = []

    def ListenForEvent(self, *args):
        self.listeners.append(args)

    def UnListenForEvent(self, *args):
        self.listeners.remove(args)

    def CreateEngineItemEntity(self, item, dimension, pos):
        if WORLD.fail_drop:
            return None
        WORLD.drops.append({"item": copy.deepcopy(item), "dimension": dimension, "pos": pos})
        return "drop%d" % len(WORLD.drops)

    def DestroyEntity(self, entity):
        if WORLD.fail_destroy:
            return False
        WORLD.entities.pop(entity, None)
        return True


WORLD = FakeWorld()
SDK = types.ModuleType("mod.server.extraServerApi")
SDK.GetServerSystemCls = lambda: FakeSystem
SDK.GetLevelId = lambda: "level"
SDK.GetEngineNamespace = lambda: "Minecraft"
SDK.GetEngineSystemName = lambda: "Engine"
SDK.GetMinecraftEnum = lambda: types.SimpleNamespace(ItemPosType=types.SimpleNamespace(CARRIED=2))
SDK.GetEngineCompFactory = lambda: FakeFactory(WORLD)
for name in ("mod", "mod.server"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["mod.server.extraServerApi"] = SDK
server_module = importlib.import_module("createNetease.server")
from createNetease.processing import new_item


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        global WORLD
        WORLD = FakeWorld()
        server_module.FACTORY = FakeFactory(WORLD)
        self.server = server_module.CreateServer("create_netease", "CreateServer")

    def put(self, pos, name, **states):
        WORLD.put(pos, name, states=states)
        key = (0, pos)
        self.server.loaded[key] = {"name": name, "seen": self.server.tick}
        return key

    def result(self, key, rpm):
        self.server.result[key] = {"rpm": rpm}

    def test_engine_tick_listener_accepts_zero_arguments(self):
        callback = next(listener[-1] for listener in self.server.listeners if listener[2] == "OnScriptTickServer")
        for unused in range(6):
            callback()
        self.assertEqual(self.server.tick, 6)
        self.assertEqual(self.server.errors, set())

    def stair(self, pos, direction, half="bottom", corner="none"):
        WORLD.put(pos, "create:cut_dripstone_stairs", states={
            "minecraft:cardinal_direction": direction, "minecraft:vertical_half": half, "create:corner": corner})
        return (0, pos)

    def test_neighbor_event_updates_stair_and_removal_restores_straight_shape(self):
        key = self.stair((0, 0, 0), "north")
        self.stair((0, 0, -1), "west")
        self.server.OnNeighbor({"dimensionId": 0, "posX": 0, "posY": 0, "posZ": 0,
                                "blockName": "create:cut_dripstone_stairs"})
        for unused in range(6):
            self.server.OnTick()
        self.assertEqual(WORLD.states[key]["create:corner"], "outer_left")
        WORLD.put((0, 0, -1), "minecraft:air")
        self.server.OnRemoved({"dimension": 0, "x": 0, "y": 0, "z": -1,
                               "fullName": "create:cut_dripstone_stairs"})
        for unused in range(6):
            self.server.OnTick()
        self.assertEqual(WORLD.states[key]["create:corner"], "none")

    def test_stair_wrench_queues_both_sides(self):
        key = self.stair((0, 0, 0), "north", corner="outer_left")
        self.server.Wrench(key, "create:cut_dripstone_stairs")
        self.assertIn(key, self.server.stair_updates)
        self.assertIn((0, (0, 0, -1)), self.server.stair_updates)
        self.assertEqual(WORLD.states[key]["minecraft:cardinal_direction"], "east")

    def test_restart_restores_inventory_for_removal(self):
        key = self.put((0, 0, 0), "create:basin")
        WORLD.tiles[key]["create_inventory"] = json.dumps([new_item("minecraft:wheat", 4)])
        self.server.UpdateNetwork()
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.assertEqual(WORLD.drops[0]["item"]["count"], 4)

    def test_tile_tick_restores_inventory_before_network_update(self):
        key = self.put((0, 0, 0), "create:basin")
        self.server.loaded.pop(key)
        WORLD.tiles[key]["create_inventory"] = json.dumps([new_item("minecraft:wheat", 4)])
        self.server.OnTileTick({"posX": 0, "posY": 0, "posZ": 0, "dimension": 0, "blockName": "create:basin"})
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.assertEqual(WORLD.drops[0]["item"]["count"], 4)

    def test_removal_reads_uncached_tile_storage(self):
        key = self.put((0, 0, 0), "create:basin")
        WORLD.tiles[key]["create_inventory"] = json.dumps([new_item("minecraft:wheat", 4)])
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.assertEqual(WORLD.drops[0]["item"]["count"], 4)

    def test_failed_removal_drop_retries_without_duplicate_refund(self):
        key = self.put((0, 0, 0), "create:basin")
        self.server.PutInventory(key, [new_item("minecraft:wheat", 4)])
        WORLD.fail_drop = True
        args = {"x": 0, "y": 0, "z": 0, "dimension": 0}
        self.server.OnRemoved(args)
        self.server.OnRemoved(args)
        self.assertEqual(len(self.server.refunds[key]), 1)
        WORLD.fail_drop = False
        for unused in range(6):
            self.server.OnTick({})
        self.assertNotIn(key, self.server.refunds)
        self.assertEqual(len(WORLD.drops), 1)

    def test_machine_removal_refunds_original_input(self):
        key = self.put((0, 0, 0), "create:millstone")
        item = new_item("minecraft:wheat", 2)
        self.server.StartJob(key, {"duration": 100, "output": []}, [item])
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.assertEqual(len(WORLD.drops), 1)
        self.assertEqual(WORLD.drops[0]["item"], item)

    def test_partial_output_removal_does_not_refund_input(self):
        key = self.put((0, 0, 0), "create:millstone")
        self.server.StartJob(key, {"duration": 100, "output": []}, [new_item("minecraft:wheat")])
        job = self.server.Load(key, "create_job", None)
        job["pending"] = [new_item("create:wheat_flour")]
        self.server.Save(key, "create_job", job)
        self.server.UpdateNetwork()
        self.server.OnRemoved({"x": 0, "y": 0, "z": 0, "dimension": 0})
        self.assertEqual(WORLD.drops[0]["item"]["newItemName"], "create:wheat_flour")

    def test_failed_hand_update_rolls_back_deposit(self):
        key = self.put((0, 0, 0), "create:basin")
        WORLD.held["p"] = new_item("minecraft:andesite", 4)
        WORLD.fail_held = True
        self.server.OnUse({"playerId": "p", "blockName": "create:basin", "dimensionId": 0, "x": 0, "y": 0, "z": 0})
        self.assertEqual(self.server.Inventory(key), [])
        self.assertEqual(WORLD.held["p"]["count"], 4)

    def test_repeated_use_is_deduplicated_across_faces(self):
        key = self.put((0, 0, 0), "create:basin")
        WORLD.held["p"] = new_item("minecraft:andesite", 4)
        args = {"playerId": "p", "blockName": "create:basin", "dimensionId": 0, "x": 0, "y": 0, "z": 0}
        for face in range(6):
            self.server.OnUse(dict(args, face=face))
        self.assertEqual(len(self.server.Inventory(key)), 1)
        self.assertEqual(WORLD.held["p"]["count"], 3)

    def test_failed_world_spawn_keeps_pending_output(self):
        key = self.put((0, 0, 0), "create:millstone")
        self.result(key, 16)
        self.server.StartJob(key, {"duration": 1, "output": [{"item": "create:wheat_flour", "count": 1}]},
                             [new_item("minecraft:wheat")])
        WORLD.fail_drop = True
        self.server.Process(key)
        self.assertEqual(len(self.server.Load(key, "create_job", None)["pending"]), 1)
        WORLD.fail_drop = False
        self.server.Process(key)
        self.assertIsNone(self.server.Load(key, "create_job", None))
        self.assertEqual(len(WORLD.drops), 1)

    def test_unpowered_job_does_not_advance(self):
        key = self.put((0, 0, 0), "create:millstone")
        self.result(key, 0)
        self.server.StartJob(key, {"duration": 100, "output": []}, [new_item("minecraft:wheat")])
        self.server.Process(key)
        self.assertEqual(self.server.Load(key, "create_job", None)["work"], 0)

    def test_work_uses_twenty_hz_durations_on_thirty_hz_script(self):
        key = self.put((0, 0, 0), "create:millstone")
        self.result(key, 16)
        self.server.StartJob(key, {"duration": 100, "output": []}, [new_item("minecraft:wheat")])
        for unused in range(5):
            self.server.Process(key)
        self.assertEqual(self.server.Load(key, "create_job", None)["work"], 20)

    def test_unloaded_chunk_is_not_retained(self):
        key = self.put((0, 0, 0), "create:shaft")
        self.server.tick = 100
        self.server.UpdateNetwork()
        self.assertNotIn(key, self.server.loaded)
        self.assertNotIn(key, self.server.result)

    def test_saved_crank_does_not_reactivate_after_restart(self):
        key = self.put((0, 0, 0), "create:hand_crank")
        self.server.Save(key, "create_settings", {"speed": 32, "until": 10000})
        self.assertEqual(self.server.SourceSpeed(key, {"name": "create:hand_crank"}), 0)

    def test_crank_keeps_wrench_reversal_when_used_again(self):
        key = self.put((0, 0, 0), "create:hand_crank")
        self.server.Save(key, "create_settings", {"speed": 32})
        self.server.Wrench(key, "create:hand_crank")
        args = {"playerId": "p", "blockName": "create:hand_crank", "dimensionId": 0, "x": 0, "y": 0, "z": 0}
        self.server.OnUse(args)
        self.assertEqual(self.server.SourceSpeed(key, {"name": "create:hand_crank"}), -32)
        self.server.tick += 31
        self.assertEqual(self.server.SourceSpeed(key, {"name": "create:hand_crank"}), 0)

    def test_lamp_uses_new_strength_on_falling_edge(self):
        key = self.put((0, 0, 0), "create:rose_quartz_lamp", **{"create:powered": True})
        WORLD.power[key] = 15
        self.server.OnRedstone({"posX": 0, "posY": 0, "posZ": 0, "dimensionId": 0, "newStrength": 0})
        self.assertFalse(WORLD.states[key]["create:powered"])

    def belt_endpoints(self):
        start = self.put((0, 0, 0), "create:shaft", **{"minecraft:block_face": "north"})
        end = self.put((3, 0, 0), "create:shaft", **{"minecraft:block_face": "south"})
        WORLD.held["p"] = new_item("create:mechanical_belt", 2)
        return start, end

    def assert_belt_restored(self, start, end):
        for key in (start, end):
            self.assertEqual(self.server.BlockName(key), "create:shaft")
            self.assertEqual(self.server.loaded[key]["name"], "create:shaft")
        self.assertEqual(WORLD.states[start]["minecraft:block_face"], "north")
        self.assertEqual(WORLD.states[end]["minecraft:block_face"], "south")
        for pos in ((1, 0, 0), (2, 0, 0)):
            self.assertEqual(self.server.BlockName((0, pos)), "minecraft:air")
            self.assertNotIn((0, pos), self.server.loaded)
        self.assertEqual(WORLD.held["p"]["count"], 2)

    def test_belt_assembly_consumes_one_item_and_sets_parts(self):
        start, end = self.belt_endpoints()
        self.server.MakeBelt("p", start, end)
        self.assertEqual(WORLD.held["p"]["count"], 1)
        for x, part in enumerate(("start", "middle", "middle", "end")):
            key = (0, (x, 0, 0))
            self.assertEqual(self.server.loaded[key]["name"], "create:mechanical_belt")
            self.assertEqual(WORLD.states[key]["create:part"], part)

    def test_belt_block_failure_rolls_back_tracking(self):
        start, end = self.belt_endpoints()
        WORLD.fail_block = (2, 0, 0)
        self.server.MakeBelt("p", start, end)
        self.assert_belt_restored(start, end)

    def test_belt_state_failure_rolls_back_tracking(self):
        start, end = self.belt_endpoints()
        WORLD.fail_state = (3, 0, 0)
        self.server.MakeBelt("p", start, end)
        self.assert_belt_restored(start, end)

    def test_belt_item_failure_rolls_back_tracking(self):
        start, end = self.belt_endpoints()
        WORLD.fail_held = True
        self.server.MakeBelt("p", start, end)
        self.assert_belt_restored(start, end)

    def test_belt_selection_shared_by_block_and_item_events(self):
        start, end = self.belt_endpoints()
        block_args = {"playerId": "p", "blockName": "create:shaft", "dimensionId": 0, "x": 0, "y": 0, "z": 0}
        self.server.OnUse(block_args)
        self.server.OnItemUse(dict(block_args, entityId="p", itemDict=WORLD.held["p"]))
        self.assertTrue(block_args["cancel"])
        self.assertEqual(self.server.belt_start["p"], start)
        self.server.OnUse(dict(block_args, x=3))
        self.assertNotIn("p", self.server.belt_start)
        self.assertEqual(WORLD.held["p"]["count"], 1)

    def test_vertical_shaft_cannot_anchor_horizontal_belt(self):
        start = self.put((0, 0, 0), "create:shaft", **{"minecraft:block_face": "up"})
        end = self.put((0, 0, 3), "create:shaft", **{"minecraft:block_face": "up"})
        WORLD.held["p"] = new_item("create:mechanical_belt", 2)
        self.server.MakeBelt("p", start, end)
        self.assertEqual(self.server.BlockName(start), "create:shaft")
        self.assertEqual(self.server.BlockName(end), "create:shaft")
        self.assertEqual(WORLD.held["p"]["count"], 2)

    def test_belt_detects_items_on_its_low_surface(self):
        key = self.put((0, 0, 0), "create:mechanical_belt",
                       **{"minecraft:block_face": "north", "create:slope": "horizontal"})
        WORLD.entities["e"] = {"dimension": 0, "pos": (0.5, 0.85, 0.5), "item": new_item("minecraft:wheat")}
        self.server.MoveBeltItems(key, 32)
        self.assertEqual(WORLD.motions["e"], (0.0625, 0, 0))
        self.server.MoveBeltItems(key, -32)
        self.assertEqual(WORLD.motions["e"], (-0.0625, 0, 0))

    def test_press_output_appears_over_depot(self):
        key = self.put((0, 2, 0), "create:mechanical_press")
        self.put((0, 0, 0), "create:depot")
        self.result(key, 16)
        self.server.StartJob(key, {"duration": 1, "output": [{"item": "create:iron_sheet", "count": 1}]},
                             [new_item("minecraft:iron_ingot")])
        self.server.Process(key)
        self.assertEqual(WORLD.drops[0]["pos"], (0.5, 1.05, 0.5))

    def test_listeners_are_released(self):
        self.server.Destroy()
        self.assertEqual(self.server.listeners, [])


if __name__ == "__main__":
    unittest.main()
