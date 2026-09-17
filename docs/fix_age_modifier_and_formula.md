# 修复记录：年龄修正 + 职业技能点公式 + 车卡测试

起因：上一轮遗留的"年龄修正没写回"。

实际排查后，这一个 bug 牵出了 6 个，另外发现职业技能点公式解析
**229 个职业里 80 个直接崩溃、43 个静默算错**。同时补了 51 个车卡测试。

最终：`pytest` 68 passed（原 17），`import app` 通过。

---

## 一、问题一：年龄修正（`_calc_derived`）

原始报告是"属性没写回"，但读代码时发现同一个函数里叠了 6 个问题。

### 1.1 属性没回传（原始 bug）

```python
age_mod = max(0, (age - 39) // 10)
if age_mod > 0 and attrs.get("_age_adjusted") is None:
    STR = max(1, STR - age_mod * 5)
    CON = max(1, CON - age_mod * 5)
    DEX = max(1, DEX - age_mod * 5)
    EDU = min(99, EDU + age_mod * 5)
    hp = max(1, (CON + SIZ) // 10)      # 只有 HP 用到了扣减后的值

return {
    "HP": hp, ...                        # STR/CON/DEX/EDU 没在返回值里
}
```

局部变量改了，但没回传。`set_investigator` 里 `attrs.update(derived)`
拿不到扣减后的属性，卡上写的还是原值。

### 1.2 派生值在修正前就算完了

`DB`、`Build`、`MOV` 都依赖 STR/DEX，但它们的计算代码在
`age_mod` 那段**之前**。即使属性回传了，这三项仍是按未扣减的值算的。

具体例子：STR=65、SIZ=60 → 总和 125 → `+1D4`。
45 岁扣 5 后 STR=60 → 总和 120 → 应该是 `0`。旧代码会错报 `+1D4`。

**修法**：把年龄修正整段移到 HP/DB/Build/MOV 之前。

### 1.3 档位边界偏移一整档

```python
age_mod = max(0, (age - 39) // 10)
```

COC 7e 的档位是 40-49、50-59、60-69……而这个公式在 49/59/69 岁才翻档：

| 年龄 | 旧公式 | 应为 |
|---|---|---|
| 39 | 0 | 0 |
| **40** | **0** | **1** |
| 49 | 1 | 1 |
| **50** | **1** | **2** |
| 59 | 2 | 2 |
| **60** | **2** | **3** |

40 岁的调查员一点都不扣，50 岁只扣 5（应扣 10）。

**修法**：`age_mod = 0 if age < 40 else (age - 40) // 10 + 1`

### 1.4 `_age_adjusted` 标记从未被写入

```python
if age_mod > 0 and attrs.get("_age_adjusted") is None:
```

`grep -rn "_age_adjusted"` 结果：**整个项目只有这一处**，只读不写。

这个防重复扣减的判断是死代码。但它也解释了为什么 bug 一直没被发现 ——
属性根本没被改过，自然也不会"重复扣减"。

**修法**：修正生效时写入 `derived["_age_adjusted"] = age_mod`，
并在 `set_investigator` 里从旧卡带过来（否则每次重新构造 `attrs`
就把标记丢了，幂等性依然失效）。

### 1.5 幸运每次都重掷

```python
luck = _roll_3d6() * 5
```

`set_investigator` 每调一次就重掷。LLM 帮用户改个名字、修个错字，
幸运值就跟着变。

**修法**：`luck = attrs.get("Luck") or _roll_3d6() * 5`，并同样在
`set_investigator` 里从旧卡继承。

### 1.6 默认年龄推算不合理

```python
if age <= 0:
    age = max(15, EDU - 5)
```

EDU=90 → 推出 85 岁 → 修正后 STR/CON/DEX 各扣 25。
`roll_attributes` 不传年龄，高 EDU 的骰点会直接产出一个垂暮老人。

这个问题此前被 1.1 掩盖了（属性没写回，看不出来）。修好写回后就会显形。

**修法**：改为固定默认 25 岁（落在无修正区间）。

---

## 二、问题二：职业技能点公式解析

修完年龄修正准备写测试时，顺手用真实数据跑了一遍 `set_occupation` ——
**229 个职业里 80 个抛 ValueError**。

### 2.1 崩溃：不认识"或"

`occupations.json` 里共 13 种公式，其中 6 种含"或"：

```
'教育×2＋力量或敏捷×2'          47 个职业
'教育×2＋外貌或敏捷×2'          11 个
'教育×2＋外貌或意志×2'           6 个
'教育×2＋外貌或敏捷或力量×2'     5 个
...
```

旧解析器用 `elif` 链逐个匹配属性名，先命中"敏捷"就
`p.replace("敏捷×", "")`，剩下 `'力量或2'` → `int()` 炸掉。

### 2.2 更隐蔽：没崩的也算错

旧解析器把各项**乘数相加**，再统一乘 EDU：

```python
mult += n           # 累加乘数
occ_points = edu * mult
```

`'教育×2＋外貌×2'` → `mult = 2+2 = 4` → `EDU × 4 = 300`。
正确应为 `EDU×2 + APP×2 = 75×2 + 45×2 = 240`。

**只有 `'教育×4'` 这一种（104 个职业）是对的。** 剩下 125 个要么崩、
要么算出偏高的点数 —— 而且是静默的。

| 状态 | 职业数 |
|---|---|
| 正确 | 104 |
| 静默算错 | 45 |
| 崩溃 | 80 |

### 2.3 新解析器

抽成独立函数 `_parse_skill_formula(formula, char) -> (点数, 说明)`：

```python
for term in formula.replace("＋", "+").split("+"):
    # 拆乘数：「外貌或敏捷×2」→ base="外貌或敏捷", mult=2
    base_part, _, mult_part = term.partition("×")
    ...
    # 收集「或」的候选，取数值最高者
    candidates = [(char[key], cn) for cn in base_part.split("或") ...]
    best_val, best_cn = max(candidates, key=lambda t: t[0])
    total += best_val * mult
```

**"或"取最高值**。规则书原意是玩家自选，但这是自动车卡工具，
取最高对调查员最有利、也最接近玩家的实际选择。
同时把备选项写进说明字符串回显给 LLM：

```
可用技能点：职业 290 点 + 兴趣 160 点 = 共 450 点
  职业点算法：教育×2＋力量或敏捷×2 = 教育(75)×2 + 敏捷(70)×2［力量/敏捷 取最高］
  兴趣点算法：智力×2 = 80×2
```

玩家想选力量而不是敏捷，看到这行就知道可以要求改。
**把决策过程暴露给 LLM，而不是黑箱算完给个数字** —— 这样 LLM
能向用户解释，用户也有机会纠正。

容错：认不出的属性名跳过（其余项照算），乘数不是数字时取 1。
宁可算出一个偏低的数，也不要中断整个车卡流程。

验证：13 种公式逐一对照手算结果，229 个职业零异常。

---

## 三、补测试：`tests/test_character_tool.py`

此前 `tests/` 只覆盖 `dice_tool` 和 `rag`，车卡逻辑一条测试都没有 ——
而技能点公式、年龄修正正是最容易错的地方。这次补了 51 个。

### 3.1 结构

| 类 | 数量 | 覆盖 |
|---|---|---|
| `TestCalcDerived` | 12 | HP/MP/SAN 公式、DB/Build 五档、MOV 三档、Luck 范围与保留 |
| `TestAgeModifier` | 16 | 档位边界（11 个 age 值）、属性回传、派生值重算、幂等、下限/上限 |
| `TestParseSkillFormula` | 12 | 8 种公式手算对照、229 个职业全量、"或"说明、容错 |
| `TestBlankCardGuard` | 4 | 空白卡不崩、`set_occupation` 拒绝并**确认没写脏数据** |
| `TestFullFlow` | 7 | 完整车卡链路、跨模块读技能值、年龄修正落盘、重复提交幂等 |

### 3.2 两个关键设计

**存储隔离用 fixture + monkeypatch**

```python
@pytest.fixture
def session(tmp_path, monkeypatch):
    import services.session_store as store
    monkeypatch.setattr(store, "_DATA_DIR", str(tmp_path))
```

顺带修了上一轮我自己引入的泄漏：`test_dice_tool.py` 的
`_fake_runtime` 默认 `sid="_test_session"`，而 `skill_check_tool`
会调 `get_active_character_id()` → `_char_dir()` → `os.makedirs()`,
每跑一次测试就在真实的 `data/characters/` 下留一个空目录。
现在那个文件也加了 `autouse=True` 的隔离 fixture。

**跨模块链路测试**

```python
def test_skill_value_readable_by_dice_tool(self, session):
    ...
    allocate_skills.func(skill_allocations={"侦查": 65}, runtime=rt)
    out = skill_check_tool.func(runtime=rt, skill_name="侦查")
    assert "65%" in out
    assert "来源：角色卡" in out
```

`character_tool` 写盘、`dice_tool` 读盘，这条链路跨两个模块 + 磁盘 +
runtime context。单独测任一模块都测不到它。

### 3.3 验证测试不是空的

写完测试后，我复刻了一份旧逻辑，用新测试的断言去跑它 ——
**如果旧代码也能过，说明测试是空的**：

```
test_attrs_written_back              ERROR  KeyError: 'STR'
test_bracket_boundaries(40岁)        FAIL
test_derived_use_adjusted_attrs      FAIL
test_default_age                     FAIL
test_known_formulas(教育×2＋外貌×2)  FAIL
test_all_real_formulas_parse         ERROR  ValueError: '力量或2'

结论：6/6 个断言能抓住旧 bug
```

这一步值得单独做。测试全绿不等于测试有效 —— 断言写松了、
或者测的根本不是修改的那条路径，都会得到一片绿色。

---

## 四、可以学的几点

**1. 一个 bug 报告背后常常有一串。**

原始报告是"属性没写回"。但那个函数里还有：派生值算序错误、
档位偏移一档、防重复标记从未写入、幸运重掷、默认年龄不合理。
它们互相掩盖 —— 属性没写回，所以档位算错看不出来；
标记没写入，所以"重复扣减"从未发生。

修 bug 时把整个函数读完，比只改报错那一行有价值得多。

**2. 静默错误比崩溃危险。**

公式解析的 80 个崩溃很快就能发现，45 个"算出 300 而不是 240"
可能永远不会被发现 —— 数字看着挺正常，只是偏高。

这类 bug 的特征：**用带默认值的读法掩盖了缺失**
（`char.get("EDU", 50)`）、**用宽泛的兜底掩盖了解析失败**
（`if mult > 0 else edu * 4`）。写这种兜底时问一句：
兜底值错了会怎样？会不会被写进磁盘、影响后续计算？

**3. 用真实数据跑一遍，不要只测手写的样例。**

如果只测 `'教育×4'` 和自己编的 `'教育×2＋敏捷×2'`，
永远发现不了"或"的问题。`occupations.json` 就在项目里，
229 条真实数据跑一遍花不到一秒。

`test_all_real_formulas_parse` 这条测试的价值就在这里 ——
将来数据文件新增了公式格式，它会立刻报警。

**4. 把决策过程暴露给 LLM。**

"或"取最高值是个自动决策。可以直接算完给个数字，也可以把
`［力量/敏捷 取最高］` 写进返回值。后者让 LLM 能向用户解释、
用户能纠正。Agent 工具的返回值不只是数据，也是给模型的上下文。

**5. 验证测试本身是否有效。**

复刻旧逻辑跑新断言，这一步花了几分钟，但确认了 6 个断言都不是空的。
否则"68 passed"只是个让人安心的数字。

---

## 五、遗留

**COC 7e 完整年龄规则未实现。**
本项目的简化版是"每档 STR/CON/DEX 各 -5、EDU +5"。
规则书的实际规则更复杂：15-19 岁扣 EDU 5、STR+SIZ 共扣 5、幸运掷两次取高；
20-39 岁 EDU 增强检定 1 次；40+ 每档增加 EDU 检定次数、
并要求玩家**自行分配**STR/CON/DEX 的扣减点数，还有 APP 的额外扣减。

这次只修了"实现与自己的意图不符"的部分，没有改设计。
要做完整规则的话，"玩家自行分配扣减"需要交互，
正好可以配合 `langgraph.types.interrupt` 实现 —— 那是学 LangGraph
human-in-the-loop 的好用例。

**`allocate_skills` 的信用评级处理。**
`set_occupation` 里 `char["skills"]["信用评级"] = credit_rating`
是直接赋值，不走技能点池。按规则信用评级应该从职业点里扣。
这次没动，属于规则实现问题，不在本次修复范围。
