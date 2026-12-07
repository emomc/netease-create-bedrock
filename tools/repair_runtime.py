"""Apply the 0.1.2 runtime fixes to current files without recopying upstream assets."""

import copy
import json
from compatibility import convert_feature, fix_stair_traits, fix_recipe_unlock
from port_upstream import ROOT, BP, RP, VERSION, read, write


def move_worldgen(folder):
    old = BP / folder
    target = (BP / ("netease_" + folder)).resolve()
    if BP.resolve() not in target.parents:
        raise ValueError("Worldgen target escapes the behavior pack")
    count = 0
    for source in sorted(old.rglob("*.json")):
        source = source.resolve()
        if BP.resolve() not in source.parents:
            raise ValueError("Worldgen source escapes the behavior pack")
        destination = target / source.name
        value = convert_feature(read(source))
        if destination.exists() and read(destination) != value:
            raise ValueError("Conflicting existing worldgen file: " + str(destination))
        write(destination, value)
        if read(destination) != value:
            raise ValueError("Worldgen write verification failed")
        # Only remove the verified source file. No recursive directory removal.
        source.unlink()
        count += 1
    return count


def main():
    report = {"version": VERSION, "scripted_stairs": [], "recipe_unlocks": 0,
              "features_moved": 0, "feature_rules_moved": 0,
              "runtime_retested": False}
    for path in sorted((BP / "blocks").rglob("*.json")):
        data = read(path)
        if fix_stair_traits(data["minecraft:block"]):
            write(path, data)
            report["scripted_stairs"].append(data["minecraft:block"]["description"]["identifier"])
    for path in sorted((BP / "recipes").rglob("*.json")):
        data = read(path)
        before = copy.deepcopy(data)
        for key, recipe in data.items():
            if key.startswith("minecraft:recipe_"):
                fix_recipe_unlock(recipe)
        if before != data:
            write(path, data)
            report["recipe_unlocks"] += 1
    for folder in ("features", "feature_rules"):
        report[folder + "_moved"] = move_worldgen(folder)
    resource = read(RP / "manifest.json")
    for pack in (BP, RP):
        manifest = read(pack / "manifest.json")
        manifest["header"]["version"] = VERSION
        for module in manifest["modules"]:
            module["version"] = VERSION
        if pack == BP:
            for dependency in manifest.get("dependencies", []):
                if dependency.get("uuid") == resource["header"]["uuid"]:
                    dependency["version"] = VERSION
        write(pack / "manifest.json", manifest)
    write(ROOT / "docs" / "runtime_fix_report.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
