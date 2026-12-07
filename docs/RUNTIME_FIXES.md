# 0.1.2 启动兼容修复

针对用户提供的 2026-10-15 07:13 启动日志修复。日志是旧版本的失败记录，不是修复版通过记录。

## 根因与修改

| 日志问题 | 根因 | 修复 |
| --- | --- | --- |
| `OnTick() takes exactly 2 arguments (1 given)` | `OnScriptTickServer` 无参数，但回调要求事件字典 | `server.py` 回调参数可省略；新增直接调用已注册回调的测试 |
| `query.block_state ... non-registered block state` | 48 种楼梯保留了上游新增转角 trait，当前引擎不注册 `minecraft:corner` | 替换为 `create:corner` 显式枚举，移除不支持的 traits，Mod Python 重算邻接转角 |
| `Recipe ... invalid unlock ingredient` | `AlwaysUnlocked` 被放进材料数组，而不是解锁对象 | 474 个配方统一改成 `"unlock": {"context": "AlwaysUnlocked"}` |
| `No definition found for feature` | 使用国际版 `features/feature_rules` 目录与旧版本声明 | 6 个特征与规则迁入网易专用目录，版本设为 `1.14.0`，补齐方块描述对象 |

楼梯保留上游模型和材质，支持内外角、上下半部及不同朝向。当前模型转角逻辑未在游戏内复测，碰撞盒仍沿用上一版的保守合并近似，不能视为原版楼梯完全等价。

`get_world_record: None` 和 `global_chat_mgr` 属于编辑器启动层信息，本次没有据此修改游戏行为。

## 文件与验证

- 双包与脚本版本同步为 `0.1.2`，UUID 不变。
- `tools/repair_runtime.py` 只修复当前内容，没有从上游覆盖全部资源，没有改动编辑器项目设置。
- `tools/port_upstream.py` 同步修正了以后重新转换时的规则。
- `tools/validate_port.py` 新增状态声明、traits、配方解锁结构、网易世界生成目录/版本/引用检查。
- 60 项自动测试通过；1204 个 JSON 与资源引用检查通过；计入 placement traits 后最高状态预算 15 位。
- `1.21.120` 静态版本预检通过；修复版没有启动游戏，`runtime_retested` 为 `false`。

## 重新测试

1. 退出正在运行的测试世界，重新打开或刷新当前 MC Studio 工程，停用其他同命名空间 Create 包。
2. 使用新的创造测试世界，确认日志出现 `[Create NetEase] Development port 0.1.2 loaded`。若显示 `0.1.1`，说明仍加载旧脚本；重新启动工作台后检查实际挂载路径，不要删除已有存档。
3. 等待至少 30 秒，确认 tick 不再刷异常，然后测试创造马达到转轴的传动。
4. 放置直线和转角楼梯，测试上下半部、四方向、拆除邻块与扳手旋转。检查是否仍有未注册状态错误。
5. 测试安山合金、转轴合成与切石/熔炼，确认不再出现解锁材料报错。
6. 世界生成需另建普通地形世界并探索新区块，不能用超平坦或下界判定特征失效。

其他功能的完整验收项目见 `TEST_MATRIX.md`。如果仍有报错，请保留从启动到进入世界的完整新日志，尤其是包版本、实际挂载路径和首次错误。

# 0.1.3 物品图标表面修复

## 修改

- 新增 `models/blocks/netease_item_overrides.geo.json`，为小/大齿轮及水车/大型水车生成独立物品几何副本。
- 修正共面冲突检测器的 Bedrock Z 轴旋转方向；仅对物品副本中冲突立方体的边界做最多 `0.007` 模型单位的内缩，保留 UV、骨骼和立方体数量。
- 仅切换四个方块的 `minecraft:item_visual.geometry`。原始模型、放置模型、齿轮旋转帧及水车世界引用保持不变。
- BP/RP、模块依赖及 Mod Python 入口同步到 `0.1.3`；重新转换时会自动生成相同副本。

## 静态验证与实机复测

四个副本的共面重叠检测均归零，重复生成结果稳定。静态检查不能确认目标客户端中的图标渲染；在 MC Studio 重新加载 `0.1.3` 后，分别检查创造栏、背包、手持、掉落和放置状态。若仍显示旧版本，关闭测试世界后刷新工程并重启 MC Studio。

# 0.1.4 水车放置尺寸修复

## 根因与修改

- `minecraft:geometry` 是世界放置模型，必须引用 `geometry.create_bedrock.create.water_wheel_block` 或 `geometry.create_bedrock.create.large_water_wheel_block`。
- `minecraft:item_visual.geometry` 仅用于创造栏、背包、手持和掉落展示，继续引用对应的 `.netease_item` 副本。
- 删除转换器中把水车世界几何复制成 `item_visual.geometry` 的特殊逻辑，避免重新移植时复发。
- 双包与 Mod Python 版本递增到 `0.1.4`。

## 重新测试

重启或刷新 MC Studio 后确认日志出现 `[Create NetEase] Development port 0.1.4 loaded`。分别放置普通水车和大型水车，测试六个方向及相邻放置；模型应落在方块尺寸内，不能出现物品模型放大或相互穿插。随后再检查创造栏、背包、手持和掉落图标没有回退到共面闪烁版本。
