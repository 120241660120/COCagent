# 修复记录：空白角色卡的防御性检查

修复对象：`agent/tools/character_tool.py`
起因：上一轮重构验证时暴露的 `KeyError: 'STR'`。

这个 bug 与 ContextVar → ToolRuntime 重构无关，是重构前就存在的应用逻辑问题。
排查过程中还发现了同源的第二个问题，比原始 bug 更严重。

最终状态：`pytest` 17 passed，`import app` 通过，5 条路径端到端验证。

---

## 一、原始问题

### 现象

```
OK  new_character:    已创建新角色卡「验证员乙」(ID: 3d771a22)
OK  get_investigator: 工具执行出错：'STR'
```

### 根因

`create_character`（`session_store.py:104`）建新卡时只存名字：

```python
save_character(sid, cid, {"name": idx["chars"][cid]["name"]})
```

而 `_format_card`（`character_tool.py:122`）直接下标访问属性：

```python
f"STR {char['STR']:>3} | CON {char['CON']:>3} | …"
```

于是"新建角色 → 立刻查看角色卡"这个很常见的流程必然 `KeyError`。

---

## 二、排查：不止一个调用点

修之前先查了 `_format_card` 的所有调用点，这一步很关键 ——
如果只在 `get_investigator` 里加判断，会漏掉另一处。

| 行 | 函数 | `char` 来源 | 空白卡会崩？ |
|---|---|---|---|
| 178 | `roll_attributes` | 函数内自己构造 | 否 |
| 236 | `set_investigator` | 函数内自己构造 | 否 |
| 247 | `get_investigator` | `load_character()` 读磁盘 | **是** |
| 356 | `set_occupation` | `load_character()` 读磁盘 | **是** |

两个从磁盘读卡的调用点都有风险。`set_occupation` 虽然有
`if char is None` 检查，但那只挡"卡不存在",挡不住"卡存在但没属性"。

**结论**：判断应该加在共用的 `_format_card` 里，一次覆盖两个调用点。
这比在每个调用点各加一遍更不容易漏。

---

## 三、发现第二个问题：静默数据损坏

顺着 `set_occupation` 往下读，发现比 `KeyError` 更糟的情况。

`set_occupation` 在调用 `_format_card` 之前，会先用属性算技能点：

```python
edu = char.get("EDU", 50)      # ← 带默认值
int_val = char.get("INT", 50)  # ← 带默认值
...
occ_points = edu * mult if mult > 0 else edu * 4
interest_points = int_val * 2
...
base = char.get("DEX", 50) // 2   # 闪避基础值
...
save_character(sid, cid, char)     # ← 写回磁盘
```

空白卡走到这里**不会报错**：`EDU` 缺失就按 50 算，得出
`occ_points = 50 × 4 = 200`，然后连同职业、技能一起写进磁盘。

**后果**：用户以为职业设好了，实际技能点是凭空捏造的。
等他后面补上真实属性（比如 EDU=75，应该是 300 点），
磁盘上那个 200 也不会被重算 —— 数据从此是错的，而且没有任何报错提示。

这类 bug 比崩溃危险得多：崩溃会立刻暴露，静默错误可能几十轮之后才被发现，
而且到那时已经没法判断哪些数据是坏的。

---

## 四、修复内容

### 1. `_format_card` 加属性完整性检查

```python
_ATTR_KEYS = ("STR", "CON", "SIZ", "DEX", "APP", "POW", "INT", "EDU")


def _format_card(char: dict) -> str:
    # create_character 建的新卡只有 {"name": ...}，没有属性字段。
    # 直接下标会 KeyError，这里先拦住并给 LLM 一句可操作的提示。
    if any(k not in char for k in _ATTR_KEYS):
        return (
            f"角色卡：{char.get('name', '未命名')}\n"
            "这张卡还没有属性值。请先用 roll_attributes 掷骰，"
            "再用 set_investigator 写入属性。"
        )
    ...
```

返回的是**给 LLM 的可操作提示**，不是抛异常、也不是一句"出错了"。
LLM 读到这句话就知道下一步该调哪个工具，能自己接着往下走。
这是写 Agent 工具的一个通用原则：错误消息是给模型看的，要包含"接下来怎么做"。

### 2. 派生值改用 `.get()`

```python
g = lambda k: char.get(k, "?")
lines = [
    ...
    f"HP {g('HP')}/{g('max_hp')} | MP {g('MP')}/{g('max_mp')} | "
    f"SAN {g('SAN')}/{g('max_san')} | Luck {g('Luck')}",
    f"DB {g('DB')} | Build {g('Build')} | MOV {g('MOV')} | 年龄 {g('age')}",
]
```

八大属性用严格检查（缺了就没法显示，直接返回提示），
派生值用宽松回落（缺了显示 `?`，不影响其余部分）。

这个区分是有意的：属性是**输入**，缺失说明流程没走完，该提示用户；
派生值是**算出来的**，理论上属性齐全时一定存在，缺失只可能是
手工编辑过 JSON 之类的异常情况 —— 这时候显示 `?` 比整张卡都看不到更有用。

### 3. `set_occupation` 加前置拦截

```python
if char is None:
    return "还没有创建角色卡。请先使用 set_investigator 创建。"
# 空白卡能过上面的 None 检查，但下面算技能点用的是 char.get("EDU", 50) 这类
# 带默认值的读法 —— 属性缺失时会按假的 EDU=50 算出 200 点写回磁盘，
# 且不报错。这种静默数据损坏比崩溃更难发现，所以在这里拦住。
if any(k not in char for k in _ATTR_KEYS):
    return (
        f"角色卡「{char.get('name', '未命名')}」还没有属性值，无法计算技能点。"
        "请先用 roll_attributes 掷骰，再用 set_investigator 写入属性。"
    )
```

放在 `char is None` 之后、职业查找之前 —— 在任何写磁盘的操作发生前就返回。

**为什么这里必须单独拦一次**：`_format_card` 的检查只能防住"显示"，
而 `set_occupation` 是在调用 `_format_card` **之前**就已经算完并写盘了。
防御要加在数据被写坏的那一步之前，不是在最后展示的那一步。

`allocate_skills` 不需要额外加 —— 它开头就检查
`if not char.get("occupation")`，而空白卡不可能有 occupation（已被上面拦住），
所以它自然走不到危险路径。

---

## 五、验证

写了个临时脚本（已删），覆盖 5 条路径：

```
1) _format_card({'name': ...})  空白卡
   -> 角色卡：空白甲 | 这张卡还没有属性值。请先用 roll_attributes 掷骰，再用 set_investigator 写入属性。

2) _format_card 属性齐全、派生缺失
   -> 角色卡：半卡 | ━━━━ 属性 ━━━━ | STR  50 | CON  60 | … （派生值显示 ?，不崩）

3) new_character -> get_investigator          ← 原来 KeyError 的路径
   -> 角色卡：空白乙 | 这张卡还没有属性值。请先用 roll_attributes 掷骰…

4) 空白卡 set_occupation（应被拦截）
   -> 角色卡「空白乙」还没有属性值，无法计算技能点。请先用 roll_attributes 掷骰…
   磁盘检查: occupation=None occ_points=None  (都应为 None)   ← 确认没写脏数据

5) 补上属性后，完整流程
   set_occupation -> 职业已设置。
   allocate -> 技能分配完成。| 剩余点数：职业 260 点 | 兴趣 160 点 | ✓ 侦查：25% → 65%
   get_investigator -> 角色卡：空白乙 | STR 50 | CON 60 | …
```

第 4 条的**磁盘检查**是关键 —— 光看返回消息不足以证明没写坏数据，
必须回头读磁盘确认 `occupation` 和 `occ_points` 都还是 `None`。

第 5 条证明防御没有误伤正常路径：属性补齐后，技能点是
`EDU=75 × 4 = 300`，扣掉侦查的 40 点剩 260，数字对得上。

其余：

```
$ pytest tests/ -q          → 17 passed
$ python -c "import app"    → IMPORT OK
```

测试目录 `data/characters/_blank_test`、`_test_session` 已清理。

---

## 六、可以学的几点

**1. 修 bug 前先查清所有调用点。**
如果只看报错栈就在 `get_investigator` 里加判断，`set_occupation`
那条路径会留着，而且那条更严重。`grep -n "_format_card"` 花了 5 秒钟，
省掉一个漏修。

**2. 防御要加在数据被破坏之前，不是在展示之前。**
`_format_card` 的检查解决的是"看不到卡"，`set_occupation` 的检查解决的是
"数据被写坏"。后者才是真问题。这两处不能合并成一处。

**3. 静默失败比崩溃危险。**
`char.get("EDU", 50)` 这种"给个默认值免得报错"的写法，在**读取用于显示**时
是合理的，在**读取用于计算然后持久化**时是危险的。
判断标准：这个默认值如果是错的，会不会被写进磁盘、影响后续决策？

**4. Agent 工具的错误消息是给模型看的。**
返回 `"工具执行出错：'STR'"` 和返回
`"这张卡还没有属性值。请先用 roll_attributes 掷骰，再用 set_investigator 写入属性。"`
对用户的差别是巨大的 —— 后者 LLM 能读懂并自己接着调工具，
前者只能干巴巴地转述给用户。

写 tool 的返回值时，把它当成"写给一个看不到你代码的同事的指令",
而不是"打印一个状态码"。

**5. 严格与宽松要分开对待。**
同一个函数里，八大属性用 `char['STR']`（严格，缺了就报错/提示），
派生值用 `char.get('HP', '?')`（宽松，缺了降级显示）。
区别在于：缺失意味着什么？属性缺失 = 流程没走完，要提示；
派生值缺失 = 数据异常，但不影响其余信息的价值。

---

## 七、遗留

`_calc_derived`（`character_tool.py:87-93`）的年龄修正仍有 bug：
40 岁以上算出的 STR/CON/DEX/EDU 衰减只用于重算 HP，没有写回返回值，
所以角色卡上的属性实际没被扣减。

这次没动，因为它属于 COC 规则实现的正确性问题，与本次防御性修复不同类。
要修的话建议同时补一个测试 —— 你的 `tests/` 目前完全没有覆盖车卡逻辑，
而技能点公式解析、年龄修正这些正是最容易出错的地方。
