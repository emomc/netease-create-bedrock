"""Inspect and minimally separate overlapping faces in Bedrock item models."""

import itertools
import math


EPSILON = 1e-6
DEFAULT_INSET = 0.001
MAX_INSET = 0.02
FACES = {
    "west": (0, 0), "east": (0, 1),
    "down": (1, 0), "up": (1, 1),
    "north": (2, 0), "south": (2, 1),
}


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def rotate(point, definition):
    pivot = definition.get("pivot", [0, 0, 0])
    x, y, z = subtract(point, pivot)
    for axis, angle in enumerate(definition.get("rotation", [0, 0, 0])):
        if axis == 2:
            # Bedrock's X-reflected model coordinates reverse the effective Z angle.
            angle = -angle
        s, c = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        if axis == 0:
            y, z = c * y - s * z, s * y + c * z
        elif axis == 1:
            x, z = c * x + s * z, -s * x + c * z
        else:
            x, y = c * x - s * y, s * x + c * y
    return tuple(value + pivot[i] for i, value in enumerate((x, y, z)))


def model_faces(geometry):
    bones = {bone["name"]: bone for bone in geometry["bones"]}
    for bone_index, bone in enumerate(geometry["bones"]):
        ancestors = []
        current = bone
        while current:
            ancestors.append(current)
            current = bones.get(current.get("parent"))
        for cube_index, cube in enumerate(bone.get("cubes", [])):
            if any(size <= 0 for size in cube["size"]):
                continue
            inflate = cube.get("inflate", bone.get("inflate", 0))
            lower = [v - inflate for v in cube["origin"]]
            upper = [cube["origin"][i] + cube["size"][i] + inflate for i in range(3)]
            for name, (axis, side) in FACES.items():
                uv = cube.get("uv")
                if isinstance(uv, dict) and name not in uv:
                    continue
                other = [i for i in range(3) if i != axis]
                vertices = []
                for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                    point = list(lower)
                    point[axis] = (lower, upper)[side][axis]
                    point[other[0]] = (lower, upper)[a][other[0]]
                    point[other[1]] = (lower, upper)[b][other[1]]
                    point = rotate(point, cube)
                    for ancestor in ancestors:
                        point = rotate(point, ancestor)
                    vertices.append(point)
                normal = cross(subtract(vertices[1], vertices[0]), subtract(vertices[2], vertices[0]))
                length = math.sqrt(dot(normal, normal))
                normal = tuple(v / length for v in normal)
                dominant = max(range(3), key=lambda i: abs(normal[i]))
                if normal[dominant] < 0:
                    normal = tuple(-v for v in normal)
                plane = tuple(round(v, 6) for v in normal) + (round(dot(normal, vertices[0]), 6),)
                polygon = [tuple(p[i] for i in range(3) if i != dominant) for p in vertices]
                yield (bone_index, cube_index, name), plane, polygon


def polygons_overlap(a, b):
    """Strict SAT intersection: shared edges alone do not cause z-fighting."""
    for polygon in (a, b):
        for p, q in zip(polygon, polygon[1:] + polygon[:1]):
            edge = subtract(q, p)
            normal = (-edge[1], edge[0])
            pa, pb = [dot(v, normal) for v in a], [dot(v, normal) for v in b]
            if min(max(pa), max(pb)) - max(min(pa), min(pb)) <= EPSILON:
                return False
    return True


def _overlap_edges(geometry):
    planes = {}
    for face, plane, polygon in model_faces(geometry):
        planes.setdefault(plane, []).append((face, polygon))
    for faces in planes.values():
        for (a, pa), (b, pb) in itertools.combinations(faces, 2):
            if a[:2] != b[:2] and polygons_overlap(pa, pb):
                yield a, b


def coplanar_overlaps(geometry):
    return list(_overlap_edges(geometry))


def separate_coplanar_faces(geometry, inset=DEFAULT_INSET, max_inset=MAX_INSET):
    """Inset only cube boundaries participating in coplanar face conflicts."""
    if inset <= 0 or max_inset < inset:
        raise ValueError("Inset bounds must be positive and max_inset >= inset")

    conflicts = list(_overlap_edges(geometry))
    if not conflicts:
        return 0.0

    graph = {}
    for first, second in conflicts:
        graph.setdefault(first, set()).add(second)
        graph.setdefault(second, set()).add(first)

    # Greedy largest-degree-first coloring gives adjacent faces distinct depths.
    colors = {}
    for face in sorted(graph, key=lambda item: (-len(graph[item]), item)):
        used = {colors[neighbor] for neighbor in graph[face] if neighbor in colors}
        color = 0
        while color in used:
            color += 1
        colors[face] = color

    deepest = max(colors.values(), default=0)
    if deepest * inset > max_inset:
        raise ValueError("Coplanar face separation exceeds the configured inset limit")

    for (bone_index, cube_index, face_name), color in colors.items():
        axis, side = FACES[face_name]
        cube = geometry["bones"][bone_index]["cubes"][cube_index]
        delta = color * inset
        if side == 0:
            cube["origin"][axis] = round(cube["origin"][axis] + delta, 6)
        cube["size"][axis] = round(cube["size"][axis] - delta, 6)
        if cube["size"][axis] <= 0:
            raise ValueError("Face separation collapsed a cube dimension")

    remaining = list(_overlap_edges(geometry))
    if remaining:
        raise ValueError("Coplanar face separation left {} conflicts".format(len(remaining)))
    return deepest * inset
