"""Deterministic kinetic graph. This module does not import the game SDK."""

from collections import deque
from createNetease.generated import DATA

CONFIG = DATA["rpm"]
OFFSETS = {k: (v["x"], v["y"], v["z"]) for k, v in DATA["offsets"].items()}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east",
            "above": "below", "below": "above", "up": "down", "down": "up"}
AXIS_SIGN = {"north": -1, "south": 1, "east": 1, "west": -1, "above": -1, "below": 1}
MAX_NODES = 4096
MAX_RPM = 256


def add(pos, delta):
    return tuple(pos[i] + delta[i] for i in range(3))


def opposite(direction):
    if direction in OPPOSITE:
        return OPPOSITE[direction]
    return ".".join(OPPOSITE[x] for x in direction.split("."))


def rotation(node):
    conf = CONFIG[node["name"]]
    raw = node.get("states", {}).get(conf.get("rotationState"), "south")
    if conf.get("rotationState") != "minecraft:block_face":
        raw = OPPOSITE.get(raw, "north")
    return conf.get("effectiveRotation", raw)


def axis(node):
    direction = rotation(node)
    return "X" if direction in ("east", "west") else "Y" if direction in ("up", "down") else "Z"


def belt_faces(node):
    states = node.get("states", {})
    face = states.get("minecraft:block_face", "north")
    orientation = "Z" if face in ("north", "south") else "X" if face in ("east", "west") else "Y"
    part = states.get("create:part", "middle")
    slope = states.get("create:slope", "horizontal")
    pulley = part in ("start", "end") or states.get("create:has_pulley", False)
    forward, backward = ("east", "west") if orientation == "Z" else ("north", "south")
    if slope == "vertical":
        forward, backward = "above", "below"
    if slope == "diagonal":
        if states.get("create:diagonal_flip", False):
            forward, backward = backward, forward
        forward, backward = "above." + forward, "below." + backward
    result = {}
    if part != "end":
        result[forward] = {"type": "conveyor"}
    if part != "start":
        result[backward] = {"type": "conveyor"}
    if pulley:
        for direction in (("north", "south") if orientation == "Z" else
                          ("east", "west") if orientation == "X" else ("above", "below")):
            result[direction] = {"type": "shaft"}
    return result


def faces(node):
    conf = CONFIG[node["name"]]
    if node["name"] == "create:mechanical_belt":
        return belt_faces(node)
    local = conf.get("faces", {})
    if node["name"] == "create:mechanical_pump":
        local = {d: {"type": "cogwheel", "sense": "invert", "alignment": "sameAxis"}
                 for d in ("east", "west")}
    mapping = DATA["directions"].get(rotation(node), DATA["directions"]["north"])
    return {mapping[d]: v for d, v in local.items() if d in mapping}


def connection(a, b, node_a, node_b):
    ta, tb = a["type"], b["type"]
    if "accepts" in a and tb not in a["accepts"]:
        return None
    if "accepts" in b and ta not in b["accepts"]:
        return None
    alignment = a.get("alignment", b.get("alignment"))
    if alignment == "sameAxis" and axis(node_a) != axis(node_b):
        return None
    if alignment == "perpendicular" and axis(node_a) == axis(node_b):
        return None
    if alignment == "equal" and rotation(node_a) != rotation(node_b):
        return None
    ratio = 1.0 if ta == tb else a.get("ratios", {}).get(tb)
    if ratio is None:
        reverse = b.get("ratios", {}).get(ta)
        ratio = 1.0 / reverse if reverse else None
    if ratio is None:
        return None
    sense = a.get("sense", b.get("sense", "equal"))
    if sense == "invert":
        ratio *= -1
    elif sense == "cross":
        ratio *= -1 if axis(node_a) == axis(node_b) else 1
    return ratio


def solve(nodes):
    """Return rpm/rpm2, capacity, impact and failure reason for each loaded node."""
    empty = {k: {"rpm": 0.0, "rpm2": 0.0, "capacity": 0.0, "impact": 0.0,
                 "status": "unpowered"} for k in nodes}
    if len(nodes) > MAX_NODES:
        for entry in empty.values():
            entry["status"] = "node_limit"
        return empty
    graph, ports, sources = {}, {}, {}

    def link(a, b, ratio):
        if not ratio:
            return
        graph.setdefault(a, []).append((b, float(ratio)))
        graph.setdefault(b, []).append((a, 1.0 / ratio))

    for key, node in nodes.items():
        config = CONFIG[node["name"]]
        port_faces = faces(node)
        ports[key] = {}
        gearbox = node["name"] in ("create:gearbox", "create:vertical_gearbox")
        for direction, face in port_faces.items():
            port = (key, direction if gearbox else int(bool(face.get("isRpm2"))))
            graph.setdefault(port, [])
            ports[key][direction] = (port, face)
        if not port_faces:
            graph.setdefault((key, 0), [])
        if gearbox:
            dirs = list(port_faces)
            for i, direction in enumerate(dirs):
                for other in dirs[i + 1:]:
                    ratio = -1 if opposite(direction) == other or AXIS_SIGN[direction] == AXIS_SIGN[other] else 1
                    link((key, direction), (key, other), ratio)
        if config.get("hasRpm2"):
            powered = node.get("powered", False)
            ratio = 0 if powered and node["name"] == "create:clutch" else (
                -1 if powered and node["name"] == "create:gearshift" else 1)
            if node["name"] == "create:sequenced_gearshift":
                ratio = 0  # A full sequence scheduler is not part of this port.
            if node["name"] == "create:rotation_speed_controller":
                ratio = 0  # Do not silently act as an unrestricted speed controller.
            graph.setdefault((key, 0), [])
            graph.setdefault((key, 1), [])
            link((key, 0), (key, 1), ratio)
        speed = node.get("source_rpm", 0)
        if config.get("isGenerator") and speed:
            sources[(key, 0)] = (float(speed), config.get("stressCapacity", 0))
    for key, directions in ports.items():
        dimension, pos = key
        for direction, (port, face) in directions.items():
            neighbor = (dimension, add(pos, OFFSETS[direction]))
            reverse = ports.get(neighbor, {}).get(opposite(direction))
            if reverse is None or repr(key) >= repr(neighbor):
                continue
            ratio = connection(face, reverse[1], nodes[key], nodes[neighbor])
            if ratio is not None:
                link(port, reverse[0], ratio)
    visited, port_results = set(), {}
    for start in graph:
        if start in visited:
            continue
        coefficients = {start: 1.0}
        queue, conflict = deque([start]), False
        while queue:
            port = queue.popleft()
            visited.add(port)
            for other, ratio in graph[port]:
                value = coefficients[port] * ratio
                if other in coefficients:
                    if abs(coefficients[other] - value) > 0.001:
                        conflict = True
                else:
                    coefficients[other] = value
                    queue.append(other)
        speeds = [sources[p][0] / factor for p, factor in coefficients.items() if p in sources]
        speed = speeds[0] if speeds else 0.0
        if any(abs(other - speed) > 0.001 for other in speeds):
            conflict = True
        capacity = sum(abs(sources[p][0]) * sources[p][1] for p in coefficients if p in sources)
        # A split shaft's consumer is counted once per connected component.
        consumers = {}
        for port, factor in coefficients.items():
            consumers[port[0]] = max(consumers.get(port[0], 0), abs(factor * speed))
        impact = sum(CONFIG[nodes[k]["name"]].get("stressImpact", 0) * rpm for k, rpm in consumers.items())
        reason = "unpowered" if not speed else "running"
        if conflict:
            reason = "conflict"
        elif any(abs(factor * speed) > MAX_RPM for factor in coefficients.values()):
            reason = "overspeed"
        elif impact > capacity + 0.001:
            reason = "overstressed"
        for port, factor in coefficients.items():
            port_results[port] = {"rpm": factor * speed if reason == "running" else 0.0,
                                  "capacity": capacity, "impact": impact, "status": reason}
    for key, node in nodes.items():
        port = (key, 0)
        if port not in port_results:
            port = next((p for p in port_results if p[0] == key), port)
        result = dict(port_results.get(port, empty[key]))
        result["rpm2"] = port_results.get((key, 1), result).get("rpm", 0)
        empty[key] = result
    return empty
