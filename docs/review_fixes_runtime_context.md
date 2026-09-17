# 代码审查与修复记录：ContextVar → ToolRuntime

审查对象：你按 `refactor_context_to_runtime.md` 做的重构。
本文档记录**我改了什么、为什么、怎么验证的**。

结论：重构主体你做对了。改动集中在键名不一致、一处逻辑写反、
以及一个我在原文档里写错、害你踩坑的地方。

最终状态：`import app` 通过，`pytest` 17 passed，完整车卡流程端到端验证通过。

---

## 一、你做对的部分（未改动）

这几处是重构里最容易搞错的地方，你都写对了：

- **`session_store.py`** — ContextVar 删除干净，注释写了原因
- **`graph.py`** — `RuntimeContext` 定义、`context_schema=RuntimeContext`、
  `ToolNode(tools, wrap_tool_call=...)` 全对
- **`app.py:67-70`** — `context=` 与 `configurable.thread_id` 分两个通道传。
  这是最反直觉的一点（放进 `configurable` 会静默拿到 `None`），你没踩
- **`module_lookup.py`** — 键名和签名都对，是唯一一开始就用 `session_id` 的文件
- **各工具的 `runtime: ToolRuntime` 签名** — 参数放在哪个位置都不影响 schema，
  `set_investigator` 里夹在默认值参数前面也没问题（已实测）

---

## 二、修复清单

### 1. 两处漏删的 import（阻塞启动）

**`agent/tools/dice_tool.py:5`**

```diff
-from services.session_store import current_character_id, current_session_id, load_character
+from services.session_store import get_active_character_id, load_character
```

**`app.py:13`**

```diff
 from services.session_store import (
-    create_character, current_character_id, current_session_id,
+    create_character,
     delete_character, delete_session_characters, get_session_meta,
```

ContextVar 声明已删，这两行还在 import，`import app` 直接 `ImportError`。

顺带把 `dice_tool.py:3` 的 `from langgraph.prebuilt import ToolRuntime` 改成
`from langchain.tools import ToolRuntime`，与其它文件统一。两者是同一个对象
（实测 `is` 相等），纯粹为了一致性。

`app.py:58-59` 两行注释掉的 `.set()` 也删了，换成一句说明性注释。

---

### 2. 键名不匹配：`sid`/`cid` → `session_id`/`character_id`（6 处）

`app.py` 传入的是 `{"session_id": ..., "character_id": ...}`，
但 6 处代码读 `runtime.context["sid"]` / `["cid"]`，运行时 `KeyError`。

统一改成完整键名。选这个方向而不是改 `RuntimeContext`，因为
`session_id` 与 `app.py` 的变量名、URL 查询参数、`_index.json` 字段名一致，
少一层心智映射。

涉及：`dice_tool.py` 1 处，`character_tool.py` 5 处。

---

### 3. `new_character` 逻辑写反（严重）

**改前：**

```python
sid = runtime.context["sid"]
result = runtime.context["result"]     # context 里从来没有 result 这个键
set_active_character(sid, result["id"])
```

**改后：**

```python
sid = runtime.context["session_id"]
result = create_character(sid, name)   # 调用它，拿返回值
set_active_character(sid, result["id"])
```

`result` 是 `create_character()` 的返回值，不是 context 里的东西。
原写法有两个后果：`KeyError: 'result'`，以及 —— 即使不报错 ——
`create_character` 从未被调用，`name` 参数收了不用，**角色卡根本不会被创建**。

---

### 4. `_log_tool_call` 键名错误

**`graph.py`**

```diff
-logger.info("执行工具%s arg=%s", name, request.tool_call["arg"])
+logger.info("执行工具: %s args=%s", name, request.tool_call["args"])
```

`ToolCall` 的键是 `args`（实测 `ToolCall.__annotations__` →
`['name', 'args', 'id', 'type']`）。因为它在 `wrap_tool_call` 里，
每次工具调用都会 `KeyError`，整个工具节点直接挂。

---

### 5. `_current_cid` 回落顺序反了（我文档里的错）

**这一处是我给的方案有问题，不是你抄错了。**

我原文档写的是：

```python
return runtime.context.get("character_id") or get_active_character_id(sid) or "default"
```

你照抄了，但这个顺序是错的。实测暴露的现象：

```
OK  new_character:    已创建新角色卡「验证员甲」(ID: 70537011)
OK  get_investigator: 还没有创建角色卡。请先使用 roll_attributes 掷骰…
```

刚创建的角色，下一个工具就找不到了。

**原因**：`runtime.context` 在一轮执行中不可变。前端传的
`character_id` 是 `"default"`，它排在前面就永远优先。而 `new_character`
把新角色写进了磁盘索引 —— 同一轮内后续工具全看不到。

这正是原来 `ContextVar.set()` 在做的事：让后续工具看见刚切换的角色。
我把它换成写磁盘，却没有相应地把读顺序反过来。

**改后**（`character_tool.py` + `dice_tool.py` 两处保持一致）：

```python
def _current_cid(runtime: ToolRuntime) -> str:
    """获取当前活跃角色 ID。

    磁盘索引优先，context 兜底。顺序很关键：runtime.context 在一轮执行中不可变，
    而 new_character 会写磁盘切换活跃角色。若先读 context，同一轮内后续工具
    仍会看到旧的 character_id，拿不到刚创建的角色卡。
    前端切角色也走 PUT /api/characters/<cid>/active 写磁盘，故磁盘是唯一真相来源。
    """
    sid = runtime.context["session_id"]
    return get_active_character_id(sid) or runtime.context.get("character_id") or "default"
```

前端切角色确实写磁盘（`static/js/app.js:131` 调 `PUT .../active`），
所以以磁盘为准是安全的，而且前端和 Agent 从此只有一个真相来源。

顺带：你定义了 `_current_cid` 但 4 处仍在直接读 context（grep 只有定义处
1 次出现）。现在 `character_tool.py` 的 4 处都改成调用它了。

---

### 6. `wrap_tool_call` 缺 try/except（我文档里的第二个错）

**这也是我原文档的疏漏，而且是这次最值得记住的一点。**

我在原文档的行为差异表里写：

> 工具抛异常 | 官方 ToolNode：默认 `handle_tool_errors=True`，返回内置英文错误模板

这句话本身没错，但我漏了一个前提：**`wrap_tool_call` 包在 ToolNode 的
错误处理之外**。我给的 `_log_tool_call` 示例没有 try/except，
于是工具内部任何异常都会绕过 `handle_tool_errors`，炸穿整个图。

实测对照：

```
--- naive wrap (无 try)   ->  RAISED: KeyError      ← 整个图挂掉
--- safe wrap  (有 try)   ->  工具执行出错：'STR'    ← 降级成一条消息
```

后果比"错误消息变英文"严重得多：你原来的 `_make_tool_node` 是
`except Exception` 全捕获，工具里的 bug 会变成一条 ToolMessage 交给 LLM，
LLM 还能解释给用户。现在会变成 HTTP 500，前端一句回复都没有。

**改后**（`graph.py`）：

```python
def _log_tool_call(request, handler):
    """保留原 _make_tool_node 的日志与容错行为。

    注意：wrap_tool_call 包在 ToolNode 的错误处理之外，这里不 try 的话
    工具内部任何异常都会炸穿整个图（前端拿到 500、一句回复都没有）。
    """
    name = request.tool_call["name"]
    logger.info("执行工具: %s args=%s", name, request.tool_call["args"])
    t0 = time.time()
    try:
        result = handler(request)
    except Exception as e:
        logger.error("工具 %s 执行出错: %s", name, e)
        return ToolMessage(
            content=f"工具执行出错：{e}",
            tool_call_id=request.tool_call["id"],
            name=name,
        )
    elapsed = time.time() - t0
    logger.info("工具 %s 完成 (%.1fs, %d chars)",
                name, elapsed, len(str(getattr(result, "content", result))))
    return result
```

副作用：`graph.py` 里的 `ToolMessage` import 重新有用了，不再是死代码。

---

### 7. 测试修复（6 个失败 → 全绿）

`tests/test_dice_tool.py` 的 6 个 `TestSkillCheckTool` 全挂，原因是
`skill_check_tool` 多了 `runtime` 参数，而 `runtime` 不在 tool schema 里，
`.invoke({...})` 传不进去。

加了两个 helper，改用 `.func()` 绕过 `@tool` 的参数校验：

```python
def _fake_runtime(sid: str = "_test_session", cid: str = "default"):
    return SimpleNamespace(context={"session_id": sid, "character_id": cid})

def _check(**kwargs) -> str:
    return skill_check_tool.func(runtime=_fake_runtime(), **kwargs)
```

6 处调用点改成 `_check(skill_name="侦查", skill_value=50, ...)`。
断言逻辑一行没动。

---

## 三、验证方式

### 1. 静态检查

```
$ grep -rn 'context\["sid"\]\|context\["cid"\]' --include=*.py .   → (none)
$ python -c "import app"                                            → IMPORT OK
```

### 2. 单元测试

```
$ pytest tests/ -q
17 passed, 2 warnings in 10.34s
```

（改动前是 `6 failed, 11 passed`。）

### 3. 端到端：真实工具 + 真实 ToolNode

写了个临时脚本（已删），用假 LLM 按固定顺序驱动真实工具，
走完整车卡流程。输出：

```
OK  new_character:    已创建新角色卡「验证员甲」(ID: 4bf33c97)
OK  set_investigator: 角色卡：验证员甲 | STR 50 | CON 60 | … | HP 11/11
OK  get_investigator: 角色卡：验证员甲 | STR 50 | CON 60 | …
OK  set_occupation:   职业已设置。| 会计师 | 信用评级 50%
OK  allocate_skills:  ✓ 侦查：25% → 65% （职业点-40)
OK  skill_check_tool: 技能：侦查（65%，来源：角色卡）| 掷骰结果：34 | 判定：成功
OK  new_character:    已创建新角色卡「验证员乙」(ID: 3d771a22)
OK  get_investigator: 工具执行出错：'STR'
```

**第 6 行是关键证据**：`来源：角色卡` + `65%` 说明
`skill_check_tool` 通过 `runtime.context` 找到了正确的会话、
读到了 `allocate_skills` 刚写进磁盘的技能值。整条注入链路通了。

**最后一行也是正确行为**：创建"验证员乙"后活跃角色正确切换，
`get_investigator` 指向新的空白卡 —— 说明修复 5 生效了。
报错本身是下面那个既存问题。

验证用的临时目录（`data/characters/_verify_session`、`_test_session`、`_t`）已清理。

---

## 四、发现但未修的既存问题

### `_format_card` 在空白角色卡上崩溃

**位置**：`agent/tools/character_tool.py:122`

```python
f"STR {char['STR']:>3} | CON {char['CON']:>3} | …"
```

`create_character` 存的是 `{"name": ...}`，没有属性字段。所以
`new_character` 之后立刻 `get_investigator`（一个很常见的流程）
必然 `KeyError: 'STR'`。

**为什么没修**：这是重构前就存在的应用逻辑问题，与 ContextVar 迁移无关
（旧代码走同一条路径也会崩），不在这次授权范围内。修复 6 已经让它
从 500 降级成一条 `工具执行出错：'STR'`，LLM 能看到并向用户解释。

**建议改法**：在 `get_investigator` 里加一道判断，属性缺失时返回
"角色卡还没有属性，请先用 roll_attributes 掷骰再 set_investigator"，
比抛 KeyError 对 LLM 友好得多。

### 遗留注释

`module_lookup.py:4`、`session_store.py:5,7-8` 还有几行注释掉的旧代码。
不影响运行，看你想不想清理。

---

## 五、这次的教训

**给你的**：三个错误里有两个是键名（`"sid"` vs `"session_id"`、
`"arg"` vs `"args"`）。这类错误 IDE 不会报，只在运行时炸。
`RuntimeContext` 已经是 `TypedDict` 了，但 `runtime.context["..."]`
的下标访问拿不到类型检查。如果想让它们在写的时候就被发现，
可以用 `dataclass` 或 Pydantic model 做 context schema，用属性访问
（`runtime.context.session_id`）替代下标。

**给我的**：我原文档里 `_current_cid` 的回落顺序和
`wrap_tool_call` 缺 try/except 这两处，都是"看起来合理但没实际跑过"
的代码。我在写那份文档时验证了 API 签名和传参方式，
但没跑通完整流程 —— 这两个 bug 只在真实执行序列里才暴露。
下次这类方案文档，示例代码应该先端到端跑一遍再写进去。

---

## 六、可以启动了

```bash
python app.py
```

界面里走一遍：新建角色 → 掷骰 → 确认属性 → 选职业 → 分配技能 → 技能检定。
重点看 `data/characters/<session_id>/` 下的文件是否落在正确的会话目录。

如果想验证这次重构的**主要动机**（多 worker 下不串号）：

```bash
pip install gunicorn
gunicorn -w 4 -b 127.0.0.1:5000 app:app
```

开两个标签页、不同会话同时车卡。这个场景在重构前是会出错的。
