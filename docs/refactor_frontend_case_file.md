# 前端重构：卷宗档案

重构对象：`templates/index.html`、`static/css/style.css`、`static/js/app.js`
配套后端改动：`app.py`（新增两个端点）、`agent/tools/dice_tool.py`（抽出判定实现）

起因：原前端是通用 SaaS 深色模板（`#1a1a2e` 靛蓝 + `#e94560` 亮粉），
与 1920s 克苏鲁的纸张/墨水/铜锈质感不搭；三个功能区挤在一条 260px 侧边栏里，
角色卡是只读文本墙，跑团时掉 HP/SAN 只能靠嘴说。

方案先做了 4 个静态示例（`mockups/`）供挑选，选定方向 A「卷宗档案」后落地。

最终状态：`pytest` 83 passed（新增 15 条），`import app` 通过，
页面渲染与静态资源 200，零外部请求。

---

## 一、改了什么

| 文件 | 前 | 后 |
|---|---|---|
| `templates/index.html` | 73 行，单侧栏 + 居中主区 | 72 行，三栏常驻 |
| `static/css/style.css` | 404 行，靛蓝/粉红 | 364 行，纸张/墨色/铜绿 |
| `static/js/app.js` | 482 行 | 678 行 |
| `app.py` | — | `PATCH /api/characters/<cid>`、`POST /api/check` |
| `agent/tools/dice_tool.py` | 判定逻辑内联在 tool 里 | 抽出 `roll_d100` / `grade_check` |

布局从「一条侧栏垂直堆三个功能区」改为三栏常驻：
左 252px 会话列表 + 知识库 | 中 弹性宽对话 | 右 298px 角色卡。
主区不再被 `max-width:700px` 锁死，宽屏不留大片空白；
角色卡从 `max-height:280px` 的内部滚动区变成整条右栏，技能列表读得下来了。

---

## 二、修掉的 bug：流式输出被冲掉

这是重构里唯一的功能性 bug 修复，也是做示例时才看清的。

旧实现（`app.js:277,280`）在收到工具事件时把状态字符串写进气泡本体，
并清空累积文本：

```js
if (data.type === "tool") {
    bubble.textContent = `正在查询: ${data.tools.join(", ")}...`;
    accumulatedText = "";          // ← 已输出的正文没了
} else if (data.type === "tool_done") {
    bubble.textContent = "正在整理回答...";
    accumulatedText = "";          // ← 同上
}
```

后端 graph 是 ReAct 循环，一轮里可能「出文本 → 调工具 → 再出文本」。
只要工具在正文之后触发，用户就会看见文字闪一下然后消失。

现在状态与正文是两个元素，正文的累积变量任何时候都不清空：

```js
let statusEl = null;   // 工具状态，独立于正文
let acc = "";          // 正文累积，任何时候都不清空

if (data.type === "tool") {
    if (!statusEl) {
        statusEl = document.createElement("div");
        statusEl.className = "tool";
        wrap.insertBefore(statusEl, body);   // 插在正文之前
    }
    statusEl.innerHTML = `<span class="blink"></span><span>正在查阅 …</span>`;
} else if (data.type === "chunk") {
    acc += data.content;
    body.textContent = stripMd(acc);
}
```

连接中断时也不再一把覆盖：已有正文就保留，只在末尾追加一行
「（连接中断，回答可能不完整）」；完全没收到正文才显示错误文案。

---

## 三、三种原生弹窗都换掉了

| 原来 | 位置 | 现在 |
|---|---|---|
| `prompt()` 改会话名 | `app.js:83` | 行内 `<input>`，Enter 提交 / Esc 取消 / 失焦保存 |
| `confirm()` 删角色 | `app.js:136` | 自定义确认框，说清「无法恢复」 |
| `alert()` 报上传错误 | `app.js:347` | 上传按钮三态 + toast |

行内重命名有个细节：`blur` 和 `keydown` 都会触发提交，
用 `settled` 标志防止 Enter 之后 blur 再跑一次导致重复请求。

上传三态是「上传中 → 上传完成 / ✕ 只支持 PDF 文件」，
非 PDF 在前端就拦掉，不发请求；后端返回的错误也进 toast 而不是 alert。

---

## 四、角色卡：可检定 + 可增减

这是这轮唯一超出原有 API 能力的需求，需要两个新端点。

### 4.1 `PATCH /api/characters/<cid>` —— 只开放 HP / MP / SAN

```python
for key, max_key in (("HP", "max_hp"), ("MP", "max_mp"), ("SAN", "max_san")):
    ...
    char[key] = max(0, min(upper, value))
```

**属性和技能刻意不开放写入。** 它们由车卡流程（`allocate_skills`）写入，
那里有点数校验；从这里放开，前端改一个请求就能绕过校验直接改技能值。
测试 `test_attributes_not_writable` 把这条边界钉住了：
传 `STR` / `skills` 会被忽略，且因无有效字段返回 400，磁盘上的值不变。

夹取在后端做，不信前端。另有一条边界：还没算派生值的空白卡缺 `max_hp`，
这时拒绝改动（400）而不是拿 1 当上限 —— 否则 HP 会被夹成 0/1。

### 4.2 `POST /api/check` —— 技能检定

原计划倾向「把技能名拼成话术走 `/chat`，让守秘人叙述结果」，
落地时改成了独立端点，因为点 🎲 的场景要的是即时结果，
走 `/chat` 要等一整轮 LLM，且会在对话里插入一条用户没说过的话。

关键是**判定逻辑不能有第二份**。原先 `skill_check_tool` 里内联着掷骰和判定，
抽成两个普通函数后由两边共用：

```python
def roll_d100(bonus_dice=0, penalty_dice=0) -> int:
    """奖励骰取十位最小值，惩罚骰取十位最大值，00 判作 100。"""

def grade_check(roll: int, skill_value: int) -> str:
    """COC 7e 成功等级判定。skill_check_tool 与 /api/check 共用这一处。"""
```

`skill_check_tool` 原来那 20 行现在是两行调用，输出格式没变。
技能值一律从角色卡读（复用 `_resolve_skill`，别名/模糊匹配跟着一起复用），
**不接受前端传值** —— 否则改一下请求就能拿任意成功率。
`test_client_cannot_supply_value` 覆盖了这点。

`TestGradeParity` 遍历 skill 0-100 × roll 1-100 全部 10,100 种组合，
逐条复核判定顺序，确保抽取过程没有改变行为。

---

## 五、氛围：只走质感，不加理解成本

这是用户明确给的一条原则，落地时贯彻到了每个标签。

**规则**：用户必须解码才能操作的词，一律用大白话；
不需要理解就能用的装饰，才留。

按这条把之前为氛围改过的 35 处词全查了一遍，改回大白话的包括：
登记簿→会话列表、立新卷→新对话、特藏→知识库、编目中→上传中、
已入架→上传完成、调查员卷宗→角色卡、销毁→删除、送出→发送、
骰记→检定结果、抄录→复制、体征→状态、余量→剩余点数。

保留的装饰：纸张质感、`⁂` 分隔符、宋体/楷体的排版分层、
顶部 `MISKATONIC UNIVERSITY · ARKHAM, MASS.`（纯背景板）、
左栏会话名旁的小编号（不可点，不影响操作）。

### 5.1 理智污染界面本身

SAN 不只是一根进度条，它决定整份文件的样子。
`applyTaint()` 按 SAN 百分比在 `.mid-sheet` 上挂档位 class，
其余全部由 CSS 驱动：

| 档位 | 触发 | 表现 |
|---|---|---|
| `san-1` | ≤ 75% | 暗角收紧，符号 `opacity:.030` |
| `san-2` | ≤ 50% | 暗角更重，字距微开，页边浮现低语 |
| `san-3` | ≤ 25% | `saturate(.86) hue-rotate(-5deg)`，正文缓慢漂移 |

跨档时 toast 给一句话（「纸上的字似乎比刚才难认了」），
让「界面变了」这件事有解释，而不是让用户怀疑显示器坏了。

### 5.2 涂黑与神话技能

`§…§` 之间的文字渲染成涂黑块，悬停只提示「此处字迹辨认不能」。
因为流式是逐字 `textContent +=`，涂黑必须等流完再转 DOM
（追加过程中 `§` 还只是普通字符）—— `applyRedaction()` 在流结束后调用一次。

铜绿 `--verdigris` 只用于「不对劲」的东西：神话技能行、低语、理智告急。
`克苏鲁神话` 是技能列表里唯一发绿的一行。

---

## 六、新手引导

空会话不再只有一句「你好，调查员」。现在是引导语 + 4 张建议卡片：
创建角色卡 / 查询规则 / 技能检定 / 模组线索。

点卡片**只往输入框填话术，不直接发送** —— 让用户看见「原来是这么问的」，
下次自己会说。这比替他发出去更有教学效果。

空态还分了三层，对应后端的三种真实状态：
无角色卡（引导去车卡）、只有名字没属性的空白卡
（对应 `_format_card` 的防御分支）、属性齐全。

---

## 七、验证

```
pytest                        83 passed（原 68 + 新增 15）
import app                    OK
GET /                         200
GET /static/css/style.css     200（19,199 bytes）
GET /static/js/app.js         200（27,265 bytes）
node --check app.js           OK
外部引用                       无
app.js 引用的 id               全部存在于模板
```

最后一项是专门查的：`app.js` 用 `$("id")` 取了 22 个元素，
逐个比对模板里的 `id=` —— 漏一个就是运行时静默失败。

**没有验证到的**：浏览器里的实际观感。霉斑位置、铜绿浓度、
`san-3` 的 `hue-rotate(-5deg)` 强度都是估的值，
其中 `hue-rotate` 取得偏保守，真跑起来可能需要加大。
这些要人眼看过才能定。

---

## 八、遗留

- `mockups/` 目录保留着 4 个方向的示例和对照页，可以删，也可以留作以后调氛围的参照。
- 只做了桌面，没写媒体查询（本轮确认的范围）。
- 会话列表旁的小编号取的是 session id 后三位，是装饰性的；
  如果觉得它仍算「需要想一下这是什么」，删掉一行 `row.dataset.no` 即可。
