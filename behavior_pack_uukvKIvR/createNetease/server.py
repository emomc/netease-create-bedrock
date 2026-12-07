from __future__ import division

import json
import random
import traceback
import mod.server.extraServerApi as serverApi
from createNetease.generated import DATA
from createNetease.kinetics import CONFIG, OFFSETS, add, faces, solve
from createNetease.processing import item_name, new_item, single_recipe, mixer_recipe, consume_ingredients
from createNetease.stairs import OFFSETS as STAIR_OFFSETS, corner_shape, stair_state

ServerSystem = serverApi.GetServerSystemCls()
FACTORY = serverApi.GetEngineCompFactory()
FACE = ("down", "up", "north", "south", "west", "east")
FACE_DELTA = ((0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0))
SIMPLE = {"create:millstone", "create:mechanical_press", "create:mechanical_mixer"}
STORAGE = {"create:basin", "create:depot", "create:blaze_burner"}


class CreateServer(ServerSystem):
    def __init__(self, namespace, name):
        super(CreateServer, self).__init__(namespace, name)
        self.level = serverApi.GetLevelId()
        self.blocks = FACTORY.CreateBlockInfo(self.level)
        self.states = FACTORY.CreateBlockState(self.level)
        self.tiles = FACTORY.CreateBlockEntityData(self.level)
        self.items = FACTORY.CreateItem(self.level)
        self.game = FACTORY.CreateGame(self.level)
        self.redstone = FACTORY.CreateRedStone(self.level)
        self.tick = 0
        self.loaded = {}
        self.buffers = {}
        self.result = {}
        self.removed = {}
        self.refunds = {}
        self.interactions = {}
        self.belt_start = {}
        self.errors = set()
        self.stair_updates = set()
        self._engine_listeners = [
            ("OnScriptTickServer", self.OnTick),
            ("ServerBlockEntityTickEvent", self.OnTileTick),
            ("ServerPlaceBlockEntityEvent", self.OnTileTick),
            ("EntityPlaceBlockAfterServerEvent", self.OnPlaced),
            ("BlockNeighborChangedServerEvent", self.OnNeighbor),
            ("BlockRemoveServerEvent", self.OnRemoved),
            ("BlockStrengthChangedServerEvent", self.OnRedstone),
            ("ServerBlockUseEvent", self.OnUse),
            ("ServerItemUseOnEvent", self.OnItemUse),
        ]
        for event, callback in self._engine_listeners:
            self.ListenForEvent(serverApi.GetEngineNamespace(), serverApi.GetEngineSystemName(),
                                event, self, callback)
        print("[Create NetEase] Development port 0.1.4 loaded")

    def Destroy(self):
        for event, callback in self._engine_listeners:
            self.UnListenForEvent(serverApi.GetEngineNamespace(), serverApi.GetEngineSystemName(),
                                  event, self, callback)
        self.loaded.clear()
        self.buffers.clear()
        self.stair_updates.clear()

    def Error(self, label):
        if label not in self.errors:
            self.errors.add(label)
            print("[Create NetEase] " + label + "\n" + traceback.format_exc())

    def Key(self, args):
        dimension = args.get("dimensionId", args.get("dimension"))
        coordinates = tuple(args.get(k, args.get("pos" + k.upper())) for k in ("x", "y", "z"))
        if dimension is None or any(v is None for v in coordinates):
            return None
        return (int(dimension), tuple(int(v) for v in coordinates))

    def Tile(self, key):
        return self.tiles.GetBlockEntityData(key[0], key[1])

    def Load(self, key, field, default):
        tile = self.Tile(key)
        if tile is None:
            return default
        raw = tile[field]
        return json.loads(raw) if raw else default

    def Save(self, key, field, value):
        tile = self.Tile(key)
        if tile is None:
            return False
        tile[field] = json.dumps(value)
        return True

    def BlockName(self, key):
        block = self.blocks.GetBlockNew(key[1], key[0])
        return (block or {}).get("name", "minecraft:air")

    def OnTileTick(self, args):
        key = self.Key(args)
        name = args.get("blockName")
        if key is None or name not in CONFIG and name not in STORAGE:
            return
        if self.removed.get(key, -100) + 2 >= self.tick:
            return
        if key not in self.loaded:
            try:
                self.buffers[key] = {"inventory": self.Load(key, "create_inventory", []),
                                     "job": self.Load(key, "create_job", None)}
            except Exception:
                self.Error("restoring machine storage")
        self.loaded[key] = {"name": name, "seen": self.tick}

    def OnPlaced(self, args):
        key = self.Key(args)
        name = args.get("fullName")
        if key is None:
            return
        if name and name.startswith("create:") and name.endswith("_stairs"):
            self.QueueStairs(key)
        if name in DATA["six_way_blocks"]:
            player = args.get("entityId")
            try:
                rot = FACTORY.CreateRot(player).GetRot() if player else None
                pitch, yaw = rot or (0, 0)
                direction = "down" if pitch > 60 else "up" if pitch < -60 else (
                    ("south", "west", "north", "east")[int((yaw + 45) // 90) % 4])
                if DATA["six_way_blocks"][name] == 180:
                    direction = {"north": "south", "south": "north", "east": "west", "west": "east",
                                 "up": "down", "down": "up"}[direction]
                self.SetStates(key, {"create:facing_direction": direction})
            except Exception:
                self.Error("placement direction")
        if name in CONFIG or name in STORAGE:
            self.OnTileTick(dict(args, blockName=name))

    def QueueStairs(self, key):
        self.stair_updates.add(key)
        for delta in STAIR_OFFSETS.values():
            self.stair_updates.add((key[0], add(key[1], delta)))

    def OnNeighbor(self, args):
        key = self.Key(args)
        name = args.get("blockName", "")
        if key is not None and name.startswith("create:") and name.endswith("_stairs"):
            self.QueueStairs(key)

    def UpdateStair(self, key):
        states = self.states.GetBlockStates(key[1], key[0]) or {}
        if "create:corner" not in states:
            return
        current = stair_state(self.BlockName(key), states)
        if current is None:
            return

        def neighbor(direction):
            other = (key[0], add(key[1], STAIR_OFFSETS[direction]))
            return stair_state(self.BlockName(other), self.states.GetBlockStates(other[1], other[0]) or {})

        self.SetStates(key, {"create:corner": corner_shape(current[0], current[1], neighbor)})

    def SetStates(self, key, updates):
        states = self.states.GetBlockStates(key[1], key[0]) or {}
        updates = {k: v for k, v in updates.items() if k in states and states[k] != v}
        if updates:
            states.update(updates)
            return self.states.SetBlockStates(key[1], states, key[0])
        return True

    def OnRedstone(self, args):
        key = self.Key(args)
        if key is not None and self.BlockName(key) == "create:rose_quartz_lamp":
            strength = args.get("newStrength")
            if strength is None:
                strength = self.redstone.GetStrength(key[1], key[0])
            self.SetStates(key, {"create:powered": strength > 0})

    def OnRemoved(self, args):
        key = self.Key(args)
        if key is None:
            return
        if args.get("fullName", "").endswith("_stairs"):
            self.QueueStairs(key)
        if self.removed.get(key) == self.tick:
            return
        self.removed[key] = self.tick
        self.loaded.pop(key, None)
        self.result.pop(key, None)
        cached = self.buffers.pop(key, {})
        try:
            # Some removal callbacks still expose tile data before its destruction.
            if not cached:
                cached = {"inventory": self.Load(key, "create_inventory", []),
                          "job": self.Load(key, "create_job", None)}
            pending = list(cached.get("inventory", []))
            job = cached.get("job")
            if job:
                pending.extend(job.get("pending", job.get("refund", [])))
            if pending:
                self.refunds.setdefault(key, []).extend(pending)
                self.Refund(key)
        except Exception:
            self.Error("machine removal refund")

    def Refund(self, key):
        pending = self.refunds.get(key, [])
        while pending:
            if not self.Drop(key, pending[0]):
                return
            pending.pop(0)
        self.refunds.pop(key, None)

    def OnTick(self, args=None):
        self.tick += 1
        if self.tick % 6:
            return
        for unused in range(min(128, len(self.stair_updates))):
            key = self.stair_updates.pop()
            try:
                self.UpdateStair(key)
            except Exception:
                self.Error("stair neighbor update")
        for key in list(self.refunds):
            try:
                self.Refund(key)
            except Exception:
                self.Error("retrying removal refund")
        try:
            self.UpdateNetwork()
            for key in list(self.loaded):
                if key in self.result:
                    try:
                        self.Process(key)
                    except Exception:
                        self.Error("processing " + self.loaded[key]["name"])
        except Exception:
            self.Error("machine update")
        if self.tick % 300 == 0:
            self.interactions = {k: v for k, v in self.interactions.items() if self.tick - v < 30}
            self.removed = {k: v for k, v in self.removed.items() if self.tick - v < 30}

    def UpdateNetwork(self):
        nodes = {}
        for key, value in list(self.loaded.items()):
            if self.tick - value["seen"] > 45 or self.BlockName(key) != value["name"]:
                self.loaded.pop(key, None)
                self.buffers.pop(key, None)
                continue
            cached = self.buffers.setdefault(key, {})
            cached["inventory"] = self.Load(key, "create_inventory", [])
            cached["job"] = self.Load(key, "create_job", None)
            if value["name"] not in CONFIG:
                continue
            node = {"name": value["name"], "states": self.states.GetBlockStates(key[1], key[0]) or {}}
            node["powered"] = self.redstone.GetStrength(key[1], key[0]) > 0
            node["source_rpm"] = self.SourceSpeed(key, node)
            nodes[key] = node
        self.result = solve(nodes)
        for key, result in self.result.items():
            states = nodes[key]["states"]
            phase = states.get("create:rotation_phase", 0)
            if result["rpm"]:
                phase = (phase + (1 if result["rpm"] > 0 else -1)) % 4
            self.SetStates(key, {"create:is_spinning": bool(result["rpm"]),
                                 "create:active_generator": bool(nodes[key]["source_rpm"]),
                                 "create:rotation_phase": phase})

    def SourceSpeed(self, key, node):
        name = node["name"]
        if not CONFIG[name].get("isGenerator"):
            return 0
        if name == "create:creative_motor":
            return self.Load(key, "create_settings", {}).get("speed", 16)
        if name == "create:hand_crank":
            settings = self.Load(key, "create_settings", {})
            # A saved absolute tick would reactivate incorrectly after rejoining.
            return settings.get("speed", 32) if self.buffers.get(key, {}).get("crank_until", 0) > self.tick else 0
        if name in ("create:water_wheel", "create:large_water_wheel"):
            # NetEase does not expose international liquid flow vectors here.
            for delta in FACE_DELTA:
                other = (key[0], add(key[1], delta))
                if self.BlockName(other) in ("minecraft:water", "minecraft:flowing_water"):
                    return 8 if name == "create:water_wheel" else 4
        return 0

    def Drop(self, key, item, offset=(0.5, 1.05, 0.5)):
        pos = tuple(key[1][i] + offset[i] for i in range(3))
        return self.CreateEngineItemEntity(item, key[0], pos)

    def Inventory(self, key):
        cached = self.buffers.setdefault(key, {})
        items = self.Load(key, "create_inventory", [])
        cached["inventory"] = items
        return items

    def PutInventory(self, key, items):
        if not self.Save(key, "create_inventory", items):
            return False
        self.buffers.setdefault(key, {})["inventory"] = items
        return True

    def Held(self, player):
        return FACTORY.CreateItem(player).GetPlayerItem(serverApi.GetMinecraftEnum().ItemPosType.CARRIED, 0, True)

    def TakeHeld(self, player, amount):
        item = self.Held(player)
        if not item or item.get("count", 0) < amount:
            return False
        item = dict(item)
        item["count"] -= amount
        return FACTORY.CreateItem(player).SpawnItemToPlayerCarried(item, player)

    def Message(self, player, text):
        FACTORY.CreateMsg(player).NotifyOneMessage(player, text)

    def Debounce(self, player, key):
        lookup = (player, key)
        previous = self.interactions.get(lookup, -100)
        self.interactions[lookup] = self.tick
        return self.tick - previous < 8

    def OnUse(self, args):
        key = self.Key(args)
        player = args.get("playerId")
        name = args.get("blockName", "")
        if key is None or not player or not name.startswith("create:"):
            return
        try:
            held = self.Held(player)
            held_name = item_name(held)
            if held_name == "create:mechanical_belt" and name == "create:shaft":
                args["cancel"] = True
                self.SelectBelt(player, key)
                return
            if held_name == "create:wrench":
                args["cancel"] = True
                if not self.Debounce(player, key):
                    self.Wrench(key, name)
                return
            if name in ("create:copycat_panel", "create:copycat_step") and held_name in DATA["copycat"]:
                args["cancel"] = True
                if not self.Debounce(player, key):
                    index = DATA["copycat"][held_name]
                    self.SetStates(key, {"create:copycat_group": index // 16, "create:copycat_variant": index % 16})
                return
            if name in ("create:creative_motor", "create:hand_crank"):
                args["cancel"] = True
                if self.Debounce(player, key):
                    if name == "create:hand_crank":
                        self.buffers.setdefault(key, {})["crank_until"] = self.tick + 30
                    return
                settings = self.Load(key, "create_settings", {})
                speed = settings.get("speed", 16)
                if name == "create:creative_motor":
                    if self.game.GetPlayerGameType(player) != 1:
                        return
                    steps = (0, 1, 2, 4, 8, 16, 32, 64, 128, 256)
                    settings["speed"] = steps[(steps.index(abs(speed)) + 1) % len(steps)] * (-1 if speed < 0 else 1)
                else:
                    settings["speed"] = -32 if speed < 0 else 32
                    self.buffers.setdefault(key, {})["crank_until"] = self.tick + 30
                self.Save(key, "create_settings", settings)
                self.Message(player, "RPM: %s" % settings["speed"])
                return
            if name in ("create:basin", "create:depot", "create:millstone"):
                args["cancel"] = True
                if self.Debounce(player, key):
                    return
                inventory = self.Inventory(key)
                if held and held.get("count", 0) > 0 and held_name != "minecraft:air":
                    if name == "create:millstone" and not single_recipe(name, held):
                        return
                    if len(inventory) >= 9:
                        return
                    deposited = dict(held)
                    deposited["count"] = 1
                    if self.PutInventory(key, inventory + [deposited]):
                        if not self.TakeHeld(player, 1):
                            self.PutInventory(key, inventory)
                elif inventory:
                    # Spawn before removing storage; a failed spawn leaves the item stored.
                    if self.Drop(key, inventory[0]):
                        self.PutInventory(key, inventory[1:])
                return
            if name == "create:blaze_burner":
                args["cancel"] = True
                if self.Debounce(player, key):
                    return
                if held_name in ("minecraft:coal", "minecraft:charcoal", "minecraft:blaze_rod") and self.TakeHeld(player, 1):
                    settings = self.Load(key, "create_settings", {})
                    settings["fuel"] = min(24000, settings.get("fuel", 0) + 1600)
                    self.Save(key, "create_settings", settings)
                return
            if name in ("create:speedometer", "create:stressometer") and not self.Debounce(player, key):
                result = self.result.get(key, {})
                self.Message(player, "RPM: %.1f | SU: %.1f / %.1f | %s" % (
                    result.get("rpm", 0), result.get("impact", 0), result.get("capacity", 0), result.get("status", "unpowered")))
        except Exception:
            self.Error("block interaction")

    def Wrench(self, key, name):
        if name in ("create:creative_motor", "create:hand_crank"):
            settings = self.Load(key, "create_settings", {})
            settings["speed"] = -settings.get("speed", 16)
            self.Save(key, "create_settings", settings)
            return
        states = self.states.GetBlockStates(key[1], key[0]) or {}
        for field, options in (("create:facing_direction", ("south", "west", "north", "east", "up", "down")),
                               ("minecraft:block_face", ("north", "east", "south", "west", "up", "down")),
                               ("minecraft:cardinal_direction", ("south", "west", "north", "east"))):
            if field in states:
                self.SetStates(key, {field: options[(options.index(states[field]) + 1) % len(options)]})
                if name.endswith("_stairs"):
                    self.QueueStairs(key)
                return

    def OnItemUse(self, args):
        held = args.get("itemDict")
        if item_name(held) != "create:mechanical_belt" or args.get("blockName") != "create:shaft":
            return
        key = self.Key(args)
        player = args.get("entityId")
        if key is None or not player:
            return
        args["ret"] = True
        try:
            self.SelectBelt(player, key)
        except Exception:
            self.Error("belt assembly")

    def SelectBelt(self, player, key):
        if self.Debounce(player, key):
            return
        start = self.belt_start.pop(player, None)
        if start is None:
            self.belt_start[player] = key
            return
        self.MakeBelt(player, start, key)

    def MakeBelt(self, player, start, end):
        if start[0] != end[0] or start == end or any(self.BlockName(k) != "create:shaft" for k in (start, end)):
            return
        delta = tuple(end[1][i] - start[1][i] for i in range(3))
        # The first port supports straight, horizontal belts only.
        if delta[1] or bool(delta[0]) == bool(delta[2]):
            return
        length = abs(delta[0] or delta[2])
        if length > 16:
            return
        direction = tuple(int(v / length) for v in delta)
        ordered = [add(start[1], tuple(direction[i] * n for i in range(3))) for n in range(length + 1)]
        if direction[0] < 0 or direction[2] > 0:
            ordered.reverse()
        face = "north" if delta[0] else "east"
        for pos in (ordered[0], ordered[-1]):
            state = self.states.GetBlockStates(pos, start[0]) or {}
            shaft_face = state.get("minecraft:block_face", "north")
            if shaft_face not in (("north", "south") if delta[0] else ("east", "west")):
                return
        if any(self.BlockName((start[0], p)) != "minecraft:air" for p in ordered[1:-1]):
            return
        before = [(p, self.blocks.GetBlockNew(p, start[0]), self.states.GetBlockStates(p, start[0]) or {},
                   self.loaded.get((start[0], p))) for p in ordered]
        changed = []
        success = True
        for i, pos in enumerate(ordered):
            if not self.blocks.SetBlockNew(pos, {"name": "create:mechanical_belt", "aux": 0}, 0,
                                           start[0], True, updateNeighbors=True):
                break
            changed.append(pos)
            key = (start[0], pos)
            if not self.SetStates(key, {"minecraft:block_face": face, "create:slope": "horizontal",
                                        "create:part": "start" if i == 0 else "end" if i == length else "middle"}):
                success = False
                break
            self.loaded[key] = {"name": "create:mechanical_belt", "seen": self.tick}
        if success and len(changed) == len(ordered) and self.TakeHeld(player, 1):
            return
        # Failed assembly restores every replaced block and leaves the belt item untouched.
        for pos, block, state, previous in before:
            if pos in changed:
                key = (start[0], pos)
                restored = self.blocks.SetBlockNew(pos, block, 0, start[0], True, updateNeighbors=True)
                if restored and state:
                    self.states.SetBlockStates(pos, state, start[0])
                self.loaded.pop(key, None)
                self.buffers.pop(key, None)
                self.result.pop(key, None)
                if restored and previous:
                    self.loaded[key] = previous

    def NearbyItems(self, key, y_offset=0.65):
        pos = add(key[1], (0, y_offset, 0))
        ids = self.game.GetEntitiesInSquareArea(None, pos, add(pos, (1, 1, 1)), key[0]) or []
        result = []
        for entity in ids:
            if FACTORY.CreateEngineType(entity).GetEngineTypeStr() != "minecraft:item":
                continue
            item = self.items.GetDroppedItem(entity, True)
            if item and item.get("count", 0) > 0:
                result.append((entity, item))
        return result

    def Process(self, key):
        name = self.loaded[key]["name"]
        rpm = self.result[key]["rpm"]
        if name == "create:mechanical_belt" and rpm:
            self.MoveBeltItems(key, rpm)
        if name not in SIMPLE:
            return
        cached = self.buffers.setdefault(key, {})
        job = self.Load(key, "create_job", None)
        cached["job"] = job
        if not rpm:
            return
        if job:
            # Script ticks run at 30 Hz; upstream processing durations use 20 Hz.
            job["work"] += 4 * max(1, min(512, abs(rpm) / 16))
            if job["work"] >= job["duration"]:
                # Materialize output decisions once so failed spawns cannot reroll bonuses.
                if "pending" not in job:
                    pending = []
                    for value in job["output"]:
                        count = sum(value.get("count", 1) for unused in range(job.get("batch", 1))
                                    if random.random() < value.get("chance", 1))
                        while count:
                            amount = min(64, count)
                            pending.append(new_item(value["item"], amount))
                            count -= amount
                    job["pending"] = pending
                    self.Save(key, "create_job", job)
                while job["pending"]:
                    output_key = (key[0], add(key[1], (0, -2, 0))) if name in (
                        "create:mechanical_press", "create:mechanical_mixer") else key
                    if not self.Drop(output_key, job["pending"][0]):
                        break
                    job["pending"].pop(0)
                    self.Save(key, "create_job", job)
                if not job["pending"]:
                    job = None
            self.Save(key, "create_job", job)
            cached["job"] = job
            return
        if name == "create:mechanical_mixer":
            self.StartMixer(key)
            return
        target = (key[0], add(key[1], (0, -2, 0))) if name == "create:mechanical_press" else key
        if self.BlockName(target) in ("create:depot", "create:millstone"):
            inventory = self.Inventory(target)
            if inventory and single_recipe(name, inventory[0]):
                original = inventory[0]
                taken = dict(original)
                taken["count"] = 1
                remaining = dict(original)
                remaining["count"] -= 1
                rest = ([remaining] if remaining["count"] else []) + inventory[1:]
                if self.PutInventory(target, rest):
                    if not self.StartJob(key, single_recipe(name, taken), [taken]):
                        self.PutInventory(target, inventory)
                return
        for entity, item in self.NearbyItems(target):
            recipe = single_recipe(name, item)
            if recipe:
                # A drop stack is processed as a single job, preserving total quantity.
                job_recipe = {"duration": recipe.get("duration", 100) * item["count"],
                              "output": recipe["output"], "batch": item["count"]}
                if self.StartJob(key, job_recipe, [item]):
                    if not self.DestroyEntity(entity):
                        self.Save(key, "create_job", None)
                        cached["job"] = None
                return

    def StartJob(self, key, recipe, refund):
        job = {"work": 0, "duration": recipe.get("duration", 100), "output": recipe["output"],
               "refund": refund, "batch": recipe.get("batch", 1)}
        if not self.Save(key, "create_job", job):
            return False
        self.buffers.setdefault(key, {})["job"] = job
        return True

    def StartMixer(self, key):
        basin = (key[0], add(key[1], (0, -2, 0)))
        if self.BlockName(basin) != "create:basin":
            return
        burner = (key[0], add(basin[1], (0, -1, 0)))
        settings = self.Load(burner, "create_settings", {}) if self.BlockName(burner) == "create:blaze_burner" else {}
        inventory = self.Inventory(basin)
        recipe = mixer_recipe(inventory, settings.get("fuel", 0) > 0)
        if not recipe:
            return
        rest = consume_ingredients(inventory, recipe["input"])
        refund = [new_item(name, count) for name, count in recipe["input"].items()]
        if not self.PutInventory(basin, rest):
            return
        if not self.StartJob(key, {"duration": 100, "output": [{"item": recipe["output"]["id"],
                                                               "count": recipe["output"]["amount"]}]}, refund):
            self.PutInventory(basin, inventory)
            return
        if recipe.get("requiresHeat"):
            settings["fuel"] = max(0, settings.get("fuel", 0) - 100)
            self.Save(burner, "create_settings", settings)

    def MoveBeltItems(self, key, rpm):
        states = self.states.GetBlockStates(key[1], key[0]) or {}
        if states.get("create:slope") != "horizontal":
            return
        face = states.get("minecraft:block_face", "north")
        along = (1, 0, 0) if face in ("north", "south") else (0, 0, -1)
        velocity = min(0.3, abs(rpm) / 512) * (1 if rpm > 0 else -1)
        for entity, item in self.NearbyItems(key):
            FACTORY.CreateActorMotion(entity).SetMotion((along[0] * velocity, 0, along[2] * velocity))
