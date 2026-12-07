"""Corner selection for custom stairs, independent of engine event timing."""

OFFSETS = {"north": (0, 0, -1), "south": (0, 0, 1), "west": (-1, 0, 0), "east": (1, 0, 0)}
LEFT = {"north": "west", "west": "south", "south": "east", "east": "north"}
OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}


def stair_state(name, states):
    if not name.endswith("_stairs"):
        return None
    if name.startswith("create:") and "create:corner" in states:
        direction = states.get("minecraft:cardinal_direction")
        half = states.get("minecraft:vertical_half")
    elif name.startswith("minecraft:") and "weirdo_direction" in states:
        direction = {0: "east", 1: "west", 2: "south", 3: "north"}.get(states["weirdo_direction"])
        half = "top" if states.get("upside_down_bit") else "bottom"
    else:
        return None
    return (direction, half) if direction in OFFSETS and half in ("top", "bottom") else None


def corner_shape(direction, half, neighbor):
    """Use the front stair for outer corners, then the back stair for inner corners."""
    if direction not in OFFSETS or half not in ("top", "bottom"):
        return "none"
    left = LEFT[direction]
    right = OPPOSITE[left]
    front = neighbor(direction)
    if front and front[1] == half and front[0] in (left, right):
        # A same-facing side stair continues the step and suppresses this corner.
        side = neighbor(OPPOSITE[front[0]])
        if side != (direction, half):
            return "outer_left" if front[0] == left else "outer_right"
    back = neighbor(OPPOSITE[direction])
    if back and back[1] == half and back[0] in (left, right):
        side = neighbor(back[0])
        if side != (direction, half):
            return "inner_left" if back[0] == left else "inner_right"
    return "none"
