# 天文馆夜场节目与提醒服务

主持人交来节目名称、顺序和当地时刻。发布台校核整份草排，观众读取正式节目表，提醒台按实际分钟实发馆内提醒。值班员可办理改时，接班员可按号查证与读取封存件。两个服务各自使用一份 SQLite 数据库，通过环回 JSON HTTP 交接。

## 运行

需要 Python 3.11 标准库。从项目根目录运行正常回归与可重跑样例。

```sh
python3 -B check_project.py
python3 -B -m tests.support
```

第一条由控制台物化的入口运行 `tests` 中的完整 `unittest` 套件。单独运行源码检出中的套件可用 `python3 -B -m unittest discover`。样例启动两台真实 HTTP 服务，使用独立临时数据库和可推进的分钟时钟，结束后清理。它会显示正式表、领取、改时、首执、馆内发布流和重开后读取的交班件。

手工启动时，请在两个终端分别运行以下命令。数据库保存在当前目录。关闭服务可用 Ctrl-C。

```sh
python3 -B -m bulletin.http --db bulletin.sqlite3 --port 8765 --reminder http://127.0.0.1:8766
python3 -B -m reminder.http --db reminder.sqlite3 --port 8766 --bulletin http://127.0.0.1:8765
```

所有端点接收 UTF-8 JSON 对象，使用 POST。可用 Python 标准库发请求。例如运行以下代码可为手工启动的发布台导入普通样例。`fold` 导入回拨夜样例。导入只补缺项，保留已有场次、草排、正式改时和业务原件。

```python
import json
from urllib.request import Request, urlopen

request = Request(
    'http://127.0.0.1:8765/seed',
    data=json.dumps({'sample': 'plain'}).encode('utf-8'),
    headers={'Content-Type': 'application/json'},
)
with urlopen(request) as response:
    print(json.load(response))
```

## 发布台接口

| 路径 | 请求字段 | 返回 |
| --- | --- | --- |
| `/session` | `session_id`, `segments` | 登记场次及钟历。同号同钟历可重试，换钟历返回 409。每个区段含 `actual_start`, `actual_end`, `local_start`。 |
| `/seed` | `sample` 为 `plain` 或 `fold` | 样例场次号和草排号。样例草排可用 `/publish` 正式公布。 |
| `/draft` | `session_id`, `draft_id`, `items` | 保存草排。每项含 `occurrence_id`, `title`, `host_order`, `local_time` 以及可选的 `appearance`。 |
| `/get_draft` | `session_id`, `draft_id` | 读取草排。 |
| `/publish` | `session_id`, `draft_id` | 原子确认整个草排并返回正式表。已公布任次可原样重列，改时须走 `/amend`。确认表允许加入新任次。 |
| `/view` | `session_id` | 最后确认版 `edition` 与 `arrangements`。已登记未公布的场次为第 0 版空表。 |
| `/amend` | `session_id`, `occurrence_id`, `request_no`, `local_time`，可选 `appearance` | `confirmed` 返回新安排和确认版号。`pending` 返回 202，可按原号同参续办。`conflict` 返回 409 和原首执。原号换参返回 409。 |
| `/close` | `session_id`, `close_no` | 冻结当轮交班件。同场同号返回原件。同号换场次返回 409。 |
| `/read_close` | `close_no` | 原封存件。未知号返回 404。 |

## 提醒台接口

| 路径 | 请求字段 | 返回 |
| --- | --- | --- |
| `/take` | `session_id`, `occurrence_id` | 正式安排与 `arrangement_id`。无正式安排返回 404，迟到的已停办安排返回 409。 |
| `/send` | `session_id`, `occurrence_id`, `arrangement_id`, `request_no` | 首执及不可变事件。同号同参复领原件。未到期返回 `not_due`，停办返回 `stale_arrangement`，换参返回 `wrong_parameters`。业务拒绝返回 409。`not_due` 后同号可续办。 |
| `/receipt` | `request_no` | `sent` 和原首执，或 `not_sent`。临时不可用时没有成功首执。 |
| `/events` | 可选 `after` 和 `limit` | 按递增 `event_id` 读取馆内持久发布流。`after` 为开区间下界，默认为 0。`limit` 范围 1 到 100，默认为 100。 |

场次号、任次号、草排号和业务原号由字母、数字、点、下划线、连字符组成，首字符为字母或数字，最长 80 字符。安排号由服务生成，按原样提交。任次属于场次，允许重名。`host_order` 为正整数且同一草排内唯一。当地时刻为 `HH:MM`，必要时用从 1 开始的 `appearance` 指定出现次序。实际区段起点包含、终点排除，`local_start` 是从当地午夜起算的分钟数。多个候选按实际分钟编号。公开节目表按实际分钟排序，同分钟采用主持顺序。缺少时刻、歧义、无效次序和跳时缺口都会使确认失败，正式表保持原样。手工启动的提醒台使用 Unix 实际分钟。有限样例以场次午夜为 0，运行样例或测试时使用夹具时钟。回拨样例在实际分钟 120 由当地 02:00 回到 01:00，两次 01:30 分别为 90 和 150，第二次 01:45 为 165。

领取保存可独立执行的正式安排。实发在提醒台一次提交事件和首执，每场每任次最多产生一个事件。事件记录 `due_minute` 和 `actual_minute`，保存真正发出的正文。回包丢失时可按原号读回。改时期间公众仍读上次确认表，直到旧安排处置查实。停办成立后，旧安排的领取副本及迟到投递都失去首次实发资格。旧提醒先实发时，改时冲突并引用原首执。交班条目按确认表逐项保存 `sent`、`not_sent` 或 `pending`，并保留可核的冲突与实发原件。后续恢复查询或继续实发不会改写既有交班件。
