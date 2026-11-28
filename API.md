# HTTP 接口

浏览器默认接收 HTML。程序请求用 `Accept: application/json` 读取相同业务结果。提交支持 `application/json` 对象及 `application/x-www-form-urlencoded`。表单的 `strokes`、`masks`、`points` 为 JSON 文本，JSON 请求中它们是数组。数字编号与版次使用十进制整数，装配平移和几何以毫米计。片样号、工作号和配准点名称采用去首尾空白后的文字。浏览器上的写入表单与以下接口相同。

| 操作 | 方法与路径 | 输入与返回 |
| --- | --- | --- |
| `pattern_import` | `POST /patterns` | `pattern`, `strokes`, `masks`, `points`。`strokes` 非空，每笔四个整数且两端不同；`masks` 中每个矩形四个整数且两边为正；`points` 中每组为名称和两个整数且没有重名。后两项可省略。201 返回 `revision`，内含全局 `id`、片样 `pattern`、片样内 `number` 和几何。 |
| 片样查询 | `GET /patterns?pattern=A`、`GET /revisions/1` | 按原号列 `revisions` 或按修订号返回 `revision`；省略原号列全体。 |
| `layout_write` | `POST /layout` | `work`, `version`, `face`, `front`, `a_revision_id`, `a_dx`, `a_dy`, `b_revision_id`, `b_dx`, `b_dy`。`face` 为 `front` 或 `back`，`front` 为正面上层片位 A 或 B。以 0 创建得 201，编辑得 200。返回 `layout`，其 `placements` 按正面从前至后排列。 |
| 装配查阅与配准 | `GET /layout?work=willow`、`POST /layout/alignment` | 查阅返回当前 `layout`、`proof_ids`、`repairs` 和 `release_ids`。未建立的工作显示创建表单，`layout` 为 null。配准提交装配表单的全部字段以及 `fixed_slot` 和 `point`。返回拟保存 `layout`、`moving_slot`、`world` 和 `offset`，预览不保存。 |
| 校样预览 | `GET /preview?work=willow` | 返回同版的 `layout` 与 `faces`。`faces` 含 `front` 与 `back`，各有无向 `segments` 和按片位的 `visible_counts`。一条线为两个端点，端点坐标是规范分数字符串。 |
| `proof_issue` | `POST /proofs`、`GET /proofs/1` | 提交 `work`, `version`, `face`。201 返回 `proof`，内含 `id`、冻结 `layout`、`reviewed_face` 与 `faces`。查阅按出样号读取同一内容。 |
| `rework_submit` | `POST /repairs`、`GET /repairs/1` | 提交 `proof_id`, `slot`, `opinion`。201 返回 `repair`。目标片样和修订取自原出样，原样晚于当前装配编辑前生成也可正常派修。 |
| `rework_review` 报完工 | `POST /repairs/1/complete` | 提交 `revision_id`。200 返回 `repair`，从 `pending_completion` 推进到 `pending_review`。修订须同原片且晚于原修订。 |
| `rework_review` 复核 | `POST /repairs/1/review` | 提交 `proof_id`。200 返回 `repair`，从 `pending_review` 推进到 `reviewed`。使用同工作号、同片位、同修后修订的较晚出样。 |
| `archive_release` | `GET /archive/new?proof_id=1`、`POST /archive` | 查阅留样资格，提交 `proof_id`。201 返回 `release`，内含新 `id`、完整冻结 `proof`、适用的 `repairs`。 |
| `archive_lookup` | `GET /archive/1` | 按定样号返回同一 `release`。修改工作或服务重开后仍以原号领取。 |
| 双面笔段翻看 | `GET /swap/strokes?work=willow&face=front` | 枚举某一面各片位的具名笔段，给出本面露/遮残段及同一实际笔段在另一面的露出情况。`face` 为 `front` 或 `back`。返回 `work`、`face`、`layout_version` 与 `strokes`，每条含 `key`（片位:修订号:笔序号）、`slot`、`revision_id`、`stroke_index`、`visible`、`fragments` 和 `opposite`。 |
| `swap_window_save` | `POST /swap/windows` | 在一面圈定一个换片窗口。`work`、`face`、旧纸 `target_slot`/`target_revision_id`/`target_stroke_index`、新纸 `source_slot`/`source_revision_id`/`source_stroke_index`，以及本面坐标 `start`、`end`（两个坐标的数组或 JSON 文本）。同一工作每面只有一份草案，首次写窗时建立。覆盖线须与窗口同一直线且两端完全重合，否则 422。201 返回该面 `draft`（含每窗 `impacts`）与 `window_id`。 |
| 换片草案查阅 | `GET /swap/drafts?work=willow`、`GET /swap/drafts/1` | 列两面草案或读单份。每窗 `impacts` 把受影响线段按 `added`（新增）、`existing`（已露旧段）、`revealed`（因换片才露出）三类分开，并给 `reusable`、`requires_receipt`、`continuation`（原签接续说明）与 `cross_face`。 |
| 窗口承认 | `POST /swap/windows/1/acknowledge` | 承认一个可先出纸的窗口。来自另一片、或同实物笔段含已露段且在另一面原本露出的窗返回 409，`requires_receipt` 为真。已出纸窗不可重复承认。 |
| `swap_output` 限定放行 | `POST /swap/outputs` | `draft_id` 与 `window_ids`（整数数组）。可先出纸的窗须先承认；旧签不可接续的窗须附该轮之后的同工作实样回执 `proof_id`，否则 409。已出纸窗重复放行返回 409 且不破坏原出纸。201 返回 `output`，含 `round_no`、`receipt_proof_id`、`window_ids`。 |
| `swap_finalize` 定样 | `POST /swap/finalize`、`GET /swap/finalizations/1` | 提交 `work`。须正背两份草案且各窗都已出纸，否则 409（`faces` 或 `pending`）。定样快照逐窗读回 `old_paper`、`new_paper`（片位、修订、笔序号、具名笔段）、`same_physical`、`reusable` 与出纸批次；重开后按号领取内容不变。 |

无效输入 422，未知工作、修订、出样、返修或定样等引用 404。过期装配或出样及不符当前审阅面的出样返回 409，`current` 提供当前装配。完工或复核的状态及证据冲突返回 409，`repair` 提供未变的记录。留样遇欠项返回 409，`pending` 为按号排序的欠项，含待完工和待复核两种。缺少具名配准点返回 422，该工作位置保持。每个错误响应包含 `error`。

装配写入、出样、返修及留样分别在一个 SQLite 写事务中完成。独立调用 Python 业务写函数时，调用方先开启 SQLite 写事务并负责提交或回滚；HTTP 入口与样例装载负责这项边界。装配、出样、返修及定样使用独立的业务编号或工作号。
