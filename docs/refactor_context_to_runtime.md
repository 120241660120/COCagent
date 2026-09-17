# 重构：ContextVar → ToolRuntime（配合官方 ToolNode）

> 本文档中所有 API 签名、传参方式、行为差异，均在本项目 venv
> (`langchain 1.3.2` / `langgraph 1.2.2`) 中实测验证过，非凭记忆推断。
> 文末「实测记录」一节列出了验证方式和原始输出。

## 当前状态：项目跑不起来

先说这个，因为它决定了重构不能分步做。

`services/session_store.py:7-8` 的两个 ContextVar 声明已被注释掉，
`app.py:58-59` 的 `.set()` 调用也注释了，但 7 处工具代码还在 import 它们：

```
$ python -c "import app"
ImportError: cannot import name 'current_character_id' from 'services.session_store'
```

所以这次重构必须一次改完才能启动。下面的清单是完整的，改完即可运行。

---

## 目标

把 `session_id` / `character_id` 从 ContextVar 副信道，迁移到 LangGraph 的
**runtime context**，并把手写的 `_make_tool_node` 换成官方 `ToolNode`
（后者负责把 `ToolRuntime` 自动注入工具）。

## 为什么改

### ContextVar 的两个问题

**问题 1：依赖线程模型，换 WSGI server 就会静默出错**

`app.py` 在视图函数里 `set()`，但 `generate()` 是生成器——真正执行发生在
Flask 返回 `Response` 之后，由 WSGI 层迭代。开发服务器下同线程，ContextVar 还在；
换 gunicorn 多 worker 或迭代发生在别的线程池，就会读到默认值 `"default"`，
把属性写进错误的角色卡。这类 bug 不报错，只是数据错，极难排查。

**问题 2：语义错位**

`session_id` 是每次请求的不可变输入，不是会被节点修改、需要 reducer 聚合的状态。
它没进 checkpoint，也不该进。

### LangGraph 1.x 的两层容器

| 层 | 用途 | 可变 | 进 checkpoint | 你的例子 |
|---|---|---|---|---|
| **State** | 应用快照，节点会改 | 是 | 是 | `messages` |
| **runtime context** | 每次调用的不可变输入 | 否 | 否 | `session_id` |

`session_id` / `character_id` 属于后者。

### ToolRuntime 对 LLM 不可见（已实测）

```python
@tool
def t(query: str, runtime: ToolRuntime) -> str: ...

t.args  # -> {'query': {'title': 'Query', 'type': 'string'}}
```

`runtime` 不出现在 schema 里，LLM 看不见也传不了。不需要 `Annotated` 包装——
参数名叫 `runtime`、类型标 `ToolRuntime` 就会被自动注入。

---

## 关键前提：必须用 ToolNode

这是上一版文档漏掉的一点，也是这次改动的核心约束。

`ToolRuntime` 的注入是 **`ToolNode` 做的**。你现在手写的
`_make_tool_node`（`agent/graph.py:47-67`）核心是：

```python
observation = tool.invoke(tool_call["args"])
```

`tool_call["args"]` 来自 LLM，里面永远不会有 `runtime`。所以如果保留手写节点，
工具会因为缺少必需参数直接报错。

**换成 `ToolNode` 后**，`langgraph/prebuilt/tool_node.py` 内部会识别工具签名里的
`ToolRuntime` 参数（源码 `_InjectedArgs.runtime`），在调用前注入。

好消息：`ToolNode` 有 `wrap_tool_call` 参数，你手写的日志不用丢（见下文步骤 3）。

---

## 改动清单

共 6 个文件。建议按顺序改，改完再启动。

### 步骤 1：恢复 `session_store.py`，删掉 ContextVar

**文件：`services/session_store.py`**

第 7-8 行两个注释掉的 ContextVar 声明，直接删除（不是取消注释）：

```python
# 删掉这两行（当前是注释状态）
# current_session_id: ContextVar[str] = ContextVar("session_id", default="default")
# current_character_id: ContextVar[str] = ContextVar("character_id", default="default")
```

第 5 行的 `from contextvars import ContextVar` 也可以删了。

**注意**：文件里其它函数（`load_character` / `save_character` /
`get_active_character_id` 等）全部保留不动，它们都是显式收 `sid` / `cid` 参数的，
本来就没问题。

---

### 步骤 2：`graph.py` 定义 context schema

**文件：`agent/graph.py`**

真实的函数名是 **`get_agent()`（第 75 行）**，不是 `create_agent()`。
State 类叫 **`MessagesState`（第 25 行）**，已经是正确的
`Annotated[list[AnyMessage], operator.add]`，**不用改**。

在 `MessagesState` 下面加一个 context schema：

```python
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]


class RuntimeContext(TypedDict):
    """每次请求的不可变上下文。由 app.py 通过 context= 传入。"""
    session_id: str
    character_id: str
```

然后在 `get_agent()` 里（第 116 行附近），给 `StateGraph` 加 `context_schema`：

```python
# 改前
builder = StateGraph(MessagesState)

# 改后
builder = StateGraph(MessagesState, context_schema=RuntimeContext)
```

---

### 步骤 3：`graph.py` 换成 ToolNode

**文件：`agent/graph.py`**

删除整个 `_make_tool_node` 函数（第 47-67 行），改用官方 `ToolNode`。

**import 增加：**

```python
from langgraph.prebuilt import ToolNode
```

**保留日志的写法**（`wrap_tool_call` 已实测可用）：

```python
def _log_tool_call(request, handler):
    """保留原 _make_tool_node 的日志行为。"""
    name = request.tool_call["name"]
    logger.info("执行工具: %s args=%s", name, request.tool_call["args"])
    t0 = time.time()
    result = handler(request)
    elapsed = time.time() - t0
    logger.info("工具 %s 完成 (%.1fs, %d chars)",
                name, elapsed, len(str(getattr(result, "content", result))))
    return result
```

**节点注册**（原第 120 行）：

```python
# 改前
builder.add_node("tool_node", lambda s: _make_tool_node(s, tools_by_name))

# 改后
builder.add_node("tool_node", ToolNode(tools, wrap_tool_call=_log_tool_call))
```

`tools_by_name` 字典（第 96 行）如果没有别处用到，可以一起删。

**行为差异，需要知道：**

| 方面 | 你的 `_make_tool_node` | 官方 `ToolNode` |
|---|---|---|
| 工具抛异常 | `try/except` → `f"工具执行出错：{e}"` | 默认 `handle_tool_errors=True`，返回内置英文错误模板 |
| 未知工具名 | `f"错误：未知工具 '{tool_name}'"` | 内部处理，消息措辞不同 |
| 多个 tool_calls | 串行 for 循环 | 支持并发 |
| 日志 | 内联 `logger.info` | 需 `wrap_tool_call`（见上） |

错误消息会从中文变成英文模板。如果你的系统提示词依赖中文错误文案，可以传自定义
`handle_tool_errors=lambda e: f"工具执行出错：{e}"`。

---

### 步骤 4：改工具签名

真实文件是 **`rule_lookup.py`** 和 **`module_lookup.py`** 两个文件，
不是上一版文档里写的 `rag_tool.py`。

需要改的位置（`grep` 实际结果，共 7 处）：

| 文件 | 行 | 工具 |
|---|---|---|
| `agent/tools/character_tool.py` | 177, 179 | `new_character` |
| `agent/tools/character_tool.py` | 206-207 | `set_investigator` |
| `agent/tools/character_tool.py` | 230-231 | `get_investigator` |
| `agent/tools/character_tool.py` | 267-268 | `set_occupation` |
| `agent/tools/character_tool.py` | 364-365 | `allocate_skills` |
| `agent/tools/dice_tool.py` | 79-80 | `skill_check_tool` |
| `agent/tools/module_lookup.py` | 14 | `module_lookup_tool` |

**不用改**：`harm_dict_tool`、`rule_lookup_tool`、`roll_attributes`、
`get_occupation`（都不读会话上下文）。

**改法**，以 `get_investigator` 为例：

```python
# 改前
from services.session_store import current_character_id, current_session_id

@tool
def get_investigator() -> str:
    """获取当前会话中已存储的调查员角色卡。"""
    sid = current_session_id.get()
    cid = current_character_id.get()
    char = load_character(sid, cid)

# 改后
from langchain.tools import ToolRuntime   # 注意是 langchain.tools

@tool
def get_investigator(runtime: ToolRuntime) -> str:
    """获取当前会话中已存储的调查员角色卡。"""
    sid = runtime.context["session_id"]
    cid = runtime.context["character_id"]
    char = load_character(sid, cid)
```

`module_lookup_tool` 同理：

```python
@tool
def module_lookup_tool(query: str, runtime: ToolRuntime) -> str:
    """搜索已上传的跑团模组内容。..."""
    collection_name = f"modules_{runtime.context['session_id']}"
```

docstring 不用改——`runtime` 不在 schema 里，LLM 看不到它。

---

### 步骤 5：处理 `new_character` 的写操作（重点）

**这一处不能机械替换。** `character_tool.py:179` 是**写**，不是读：

```python
result = create_character(sid, name)
current_character_id.set(result["id"])   # <- 创建后切换活跃角色
```

runtime context 是不可变的，没有 `.set()`。这个「创建后自动切为活跃角色」的行为
需要换个落点。

**推荐做法：让活跃角色 ID 以磁盘为准，不再从 context 读。**

`session_store.py` 里已经有现成的函数：

- `get_active_character_id(sid)`（第 108 行）— 从 `_index.json` 读
- `set_active_character(sid, cid)`（第 113 行）— 写回 `_index.json`

而 `create_character`（第 95-105 行）在创建第一张卡时已经会自动设 active。

于是：

```python
# character_tool.py — new_character
@tool
def new_character(name: str, runtime: ToolRuntime) -> str:
    """为当前会话创建一个新的空白角色卡槽位。..."""
    sid = runtime.context["session_id"]
    result = create_character(sid, name)
    set_active_character(sid, result["id"])   # 写磁盘，替代 ContextVar.set()
    return f"已创建新角色卡「{result['name']}」(ID: {result['id']})。..."
```

其余读 `character_id` 的工具，改成从磁盘读活跃 ID：

```python
def _current_cid(runtime: ToolRuntime) -> str:
    """取当前活跃角色 ID：优先 context，回落到磁盘索引。"""
    sid = runtime.context["session_id"]
    return runtime.context.get("character_id") or get_active_character_id(sid) or "default"
```

**为什么这样更好**：前端切换角色时走的是
`PUT /api/characters/<cid>/active`（`app.py:209`），本来就写磁盘。
让工具也以磁盘为准，前端和 Agent 就只有一个真相来源，不会打架。

---

### 步骤 6：`app.py` 传 context

**文件：`app.py`**

**关键实测结论：runtime context 必须用 `context=` 关键字参数传，
放进 `configurable` 读不到（会是 `None`）。** 上一版文档这里是错的。

```python
# 删掉第 58-59 行两个注释掉的 .set()
# current_session_id.set(session_id)
# current_character_id.set(character_id)

def generate():
    config = {"configurable": {"thread_id": session_id}}   # thread_id 仍走 configurable
    input_state = {"messages": [HumanMessage(content=user_message)]}

    for chunk in get_agent().stream(
        input_state,
        config,
        context={                       # <- runtime context 走这里
            "session_id": session_id,
            "character_id": character_id,
        },
        stream_mode=["updates", "messages"],
    ):
        ...
```

两者分工：

- `configurable.thread_id` → checkpointer 用，决定读写哪条会话历史
- `context=` → runtime context，注入到 `ToolRuntime.context`

**另外**：`app.py:13` 那行 import 要删掉 `current_character_id, current_session_id`
两个名字（`create_character` 等其余保留）。

---

## 验证

### 1. 先确认能 import

```bash
.venv/Scripts/python.exe -c "import app; print('ok')"
```

这一步能过，说明 ContextVar 的引用清干净了。

### 2. 跑测试

```bash
.venv/Scripts/python.exe -m pytest tests/ -v
```

`tests/test_dice_tool.py` 会挂——`skill_check_tool` 多了 `runtime` 参数。
需要造一个假 runtime：

```python
from types import SimpleNamespace

def _fake_runtime(sid="test_sid", cid="test_cid"):
    return SimpleNamespace(context={"session_id": sid, "character_id": cid})

# 调用时
result = skill_check_tool.func(skill_name="侦查", runtime=_fake_runtime())
```

注意用 `.func()` 绕过 `@tool` 的 schema 校验（因为 `runtime` 不在 schema 里，
`.invoke({...})` 传不进去）。

### 3. 端到端

启动后在界面里走一遍：新建角色 → 掷骰 → 选职业 → 分配技能 → 技能检定。
重点看 `data/characters/<session_id>/` 下的文件是否写到了正确的会话目录。

### 4. 多 worker（可选，但这是重构的主要动机）

```bash
pip install gunicorn
gunicorn -w 4 -b 127.0.0.1:5000 app:app
```

并发开两个浏览器标签、不同会话同时车卡，确认角色卡不串。
这个场景在改之前是会出错的。

---

## 实测记录

以下结论均在本项目 venv 内跑脚本验证，不是从文档推断的。

**1. `context=` 有效，`configurable` 无效**

构造一个带 `context_schema` 的最小图 + `ToolNode`，工具打印 `runtime.context`：

```
A) context= kwarg   -> ctx={'session_id': 'S_ctx', ...}  sid=S_ctx
B) configurable     -> ctx=None                          sid=MISSING
C) stream + thread_id + context=  -> sid=S_stream
```

C 组用的是 `SqliteSaver` + `thread_id` + `stream_mode=["updates","messages"]`，
即 `app.py` 的真实调用形态，同样正常。

**2. `ToolRuntime` 不进 tool schema**

```
t.args -> {'query': {'title': 'Query', 'type': 'string'}}
```

**3. `wrap_tool_call` 可用**

```
D) wrap_tool_call
   [wrap] name=probe_tool args={'query': 'x'}
   [wrap] done -> 'ok sid=S1'
   -> ok sid=S1
```

**4. `ToolNode` 内部确实做 runtime 注入**

`langgraph/prebuilt/tool_node.py` 第 541 行 `injected_args.runtime`，
以及 `_InjectedArgs` 结构（第 568 行起）的 docstring。

**5. `ToolNode.__init__` 的可用参数**

```
tools, name='tools', tags=None,
handle_tool_errors=<default>, messages_key='messages',
wrap_tool_call=None, awrap_tool_call=None
```

---

## 官方文档

链接来自搜索结果。**这几个域名在本机被网络策略拦了，我没能逐个打开确认**，
所以上面的 API 细节我全部改用 venv 内的 docstring 和实测替代。
如果链接 404，去 `reference.langchain.com` 搜类名。

**ToolRuntime / runtime context**
- [Tools — docs.langchain.com](https://docs.langchain.com/oss/python/langchain/tools)
- [ToolRuntime API 参考](https://reference.langchain.com/python/langgraph.prebuilt/tool_node/ToolRuntime)
- [InjectedStore / InjectedState / ToolRuntime / Runtime Context 的区别](https://forum.langchain.com/t/difference-between-injectedstore-injectedstate-toolruntime-runtime-context/1995)

**State / reducer / context_schema**
- [Use the graph API](https://docs.langchain.com/oss/python/langgraph/use-graph-api)
- [StateGraph API 参考](https://reference.langchain.com/python/langgraph/graph/state/StateGraph)
- [concepts/low_level.md](https://github.com/langchain-ai/langgraph/blob/main/docs/docs/concepts/low_level.md)

**ToolNode / InjectedState（备选方案）**
- [langgraph.prebuilt 模块索引](https://reference.langchain.com/python/langgraph.prebuilt)
- [InjectedState API 参考](https://reference.langchain.com/python/langgraph.prebuilt/tool_node/InjectedState)

---

## 学到什么

1. **State vs runtime context 的分界线** — 可变/进 checkpoint/需 reducer 的是
   State；每次调用传入、不变的是 context。这是 LangGraph 1.x 的核心设计。

2. **注入是 `ToolNode` 的职责** — 不是 `@tool` 装饰器的。这解释了为什么手写
   tool node 会拿不到 `runtime`，也说明「用框架的预制件」和「自己实现」之间
   有隐含契约。

3. **`ToolRuntime` 的完整字段**（实测 dataclass fields）：
   ```
   state, context, config, stream_writer,
   tool_call_id, store, tools, execution_info, server_info
   ```
   其中 `stream_writer` 以后可以用来在工具里向前端推进度
   （比如"正在检索规则书第 3 页…"）。

4. **ContextVar 不是上下文传递机制** — 它是协程/线程局部存储。单进程同步代码
   里能用，一旦换 WSGI server、加异步、或拆成远程服务就会出诡异 bug。

---

## 后续：真正需要 State 的东西

这次重构只搬了「不可变输入」。等你想练 reducer，可以往 State 加真正会变的：

```python
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    dice_history: Annotated[list[dict], operator.add]   # 本次会话所有掷骰记录
    pending_confirmation: str | None                    # 配合 interrupt 做危险信息确认
```

`dice_history` 用 `operator.add` 累加就是一个真实的 reducer 用例——
多个节点各自 append，框架负责合并。这比把 `session_id` 塞进 State 更能说明
reducer 存在的意义。

---

## 风险评估

- 改动文件：6 个（`session_store.py` / `graph.py` / `character_tool.py` /
  `dice_tool.py` / `module_lookup.py` / `app.py`）
- 项目当前已无法启动，这次改动是**修复 + 重构**一起做
- `new_character` 的写操作（步骤 5）需要设计决策，不是机械替换
- 工具错误消息会从中文变英文（除非传自定义 `handle_tool_errors`）
- `tests/test_dice_tool.py` 需要同步改

**建议**：在 `feat/runtime-context` 分支上做，按步骤 1→6 顺序改，
每步之后跑一次 `python -c "import app"` 确认没有新的 import 错误。
全部改完再启动服务做端到端测试。
