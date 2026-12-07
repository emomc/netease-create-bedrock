# Mod Python 接口核对

核对日期：2026-10-15。核对来源为网易官方在线文档与用户提供的旧版启动日志；这里记录接口契约，不代表修复版已经通过真实网易 SDK 验收。

## 事件

[方块事件](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/事件/方块.html)

| 事件 | 使用字段 | 用途 |
| --- | --- | --- |
| `ServerBlockEntityTickEvent` | `blockName`, `dimension`, `posX/posY/posZ` | 跟踪模拟距离内机器，恢复库存与任务 |
| `ServerPlaceBlockEntityEvent` | 同上 | 新放置方块实体初始化 |
| `EntityPlaceBlockAfterServerEvent` | `fullName`, `entityId`, `dimensionId`, `x/y/z` | 六方向状态与运行登记 |
| `BlockRemoveServerEvent` | `fullName`, `dimension`, `x/y/z` | 清除动力节点，尝试返还存料 |
| `ServerBlockUseEvent` | `playerId`, `blockName`, `dimensionId`, `x/y/z`, `cancel` | 工具与机器交互 |
| `BlockStrengthChangedServerEvent` | `newStrength`, `dimensionId`, `posX/posY/posZ` | 灯的红石上升/下降沿 |
| `BlockNeighborChangedServerEvent` | `blockName`, `dimensionId`, `posX/posY/posZ` | 自定义楼梯转角重算 |

方块实体 tick 的文档频率为每秒 20 次，游戏退出时可能取不到方块实体。`ServerBlockUseEvent` 是持续触发的事件，代码按玩家、维度、坐标去重，去重键不包含点击面。

[世界事件](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/事件/世界.html)中的 `OnScriptTickServer` 频率为每秒 30 次，并且没有事件参数。用户日志中的 `OnTick() takes exactly 2 arguments (1 given)` 证实引擎是无参数调用；回调现在为 `OnTick(self, args=None)`，测试直接调用已注册回调而不传字典。每 6 个脚本 tick 重算动力并推进 4 个上游加工 tick，避免把 20 Hz 配方计时直接当作 30 Hz 计时。

[物品事件](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/事件/物品.html)

`ServerItemUseOnEvent` 使用 `entityId`, `itemDict`, `blockName`, `dimensionId`, `x/y/z`，通过 `ret=True` 取消物品使用。它与 `ServerBlockUseEvent` 进入同一个皮带组装处理器，共享去重。皮带物品不再配置 `minecraft:block_placer`，避免第二个创建入口。

## 持久化

[方块实体接口](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/接口/方块/方块实体.html)

`CreateBlockEntityData(levelId).GetBlockEntityData(dimension, pos)` 返回支持直接键赋值的对象或 `None`。缺失键返回 `None`。文档不支持嵌套就地修改或混合类型列表，因此本项目使用 `tile[field] = json.dumps(value)` 写入完整字符串，读取后解析，不依赖嵌套列表原地保存。

库存扣除、任务创建和掉落物生成是多个接口调用，不具备事务原子性。服务器强制关闭、区块恰好卸载或回滚写入失败仍需实测，不能以模拟 SDK 测试代替。

## 状态与红石

[方块状态](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/接口/方块/方块状态与附加值.html)使用 `CreateBlockState(levelId).SetBlockStates(pos, data, dimensionId)`，返回是否成功的布尔值，仅适用于已加载区块。

[红石接口](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/接口/方块/红石.html)使用 `CreateRedStone(levelId).GetStrength(pos, dimensionId)`，返回 0 到 15。灯优先采用事件中的 `newStrength`，避免信号下降沿读取旧值。

[自定义方块组件](https://mc.163.com/dev/mcmanual/mc-dev/mcguide/20-玩法开发/15-自定义游戏内容/2-自定义方块/1-JSON组件.html)确认了 `netease:block_entity.tick/movable`、`netease:listen_block_remove.value` 和 `netease:redstone.type="consumer"` 的结构。其余上游 Minecraft 组件的完整目标引擎 schema 尚未在游戏内验收。

[世界方块管理](https://mc.163.com/dev/mcmanual/mc-dev/mcdocs/1-ModAPI/接口/世界/方块管理.html)确认 `SetBlockNew(pos, blockDict, oldBlockHandling, dimensionId, isLegacy, updateNeighbors)` 的参数顺序。皮带组装使用替换模式 `0`、传统 aux 模式 `True` 和 `updateNeighbors=True`，失败时恢复原方块与状态。接口仅支持已加载地形，返回是否发生改变。

## 静态目标

内容基线固定为 `1.21.120`，证据是本机 `D:\MCStudioDownload\MCX64Editor\Game\data\behavior_packs\vanilla\manifest.json`。用户提供的日志已证实旧版进入了资源解析和脚本回调阶段，但没有明确的运行时版本上限；仍未找到工程对应的实际游戏版本配置。若新日志报告更低基线，须重新适配全部相关内容版本，不只是清单。原版渲染控制器 `controller.render.default` 与 `controller.render.armor` 依赖目标游戏自带资源，已确认本机编辑器资源包含它们。

## 配方和世界生成

本机原版 `recipes/crafting_table.json` 使用 `"unlock": {"context": "AlwaysUnlocked"}`。`context` 是整个解锁对象的类型，不能放进用于列举材料的数组。旧版的 `[{"context":"AlwaysUnlocked"}]` 被引擎当作无效材料，产生 `invalid unlock ingredient`；474 个配方均改为对象形态。需要材料解锁时仍使用 `[{"item":"..."}]` 或 `[{"tag":"..."}]`。

[自定义特征](https://mc.163.com/dev/mcmanual/mc-dev/mcguide/20-玩法开发/15-自定义游戏内容/4-自定义维度/4-自定义特征.html)要求定义位于 `netease_features/`、规则位于 `netease_feature_rules/`，自网易 1.21 起版本为 `1.14.0`，文件名与 identifier 的冒号后部分一致。6 个特征及规则已按这些要求迁移，`may_replace` 统一使用本机原版示例的方块描述对象。天然生成仍需普通世界的新区块验证，超平坦或下界不能替代该测试。

旧版的 `minecraft:corner_and_cardinal_direction` 与 `minecraft:connection` 楼梯 traits 来自上游 1.26 内容，当前基线不注册 `minecraft:corner`。保留已支持的朝向/上下半部 placement traits，转角改为显式声明的 `create:corner`，由放置、拆除、邻方块事件和扳手旋转触发重算。原版楼梯邻居按 `weirdo_direction`、`upside_down_bit` 读取；实际混接方向仍须实机核对。
