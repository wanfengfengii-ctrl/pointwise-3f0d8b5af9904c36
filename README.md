# 邻声讲座声道服务

导播给甲、乙两位讲者接麦和校音，开讲后逐拍送出公共声音与个人耳返。听众按拍听公共声道。讲者逐拍选择播放或跳过，结束后仍可用原请求号核对当时的声音。值班导播用散场号复听公共声道和各席的实际播放。

## 运行

需要 Python 3.11，使用标准库。服务仅绑定 `127.0.0.1`。在工程根目录运行。

```sh
python3 -B check_project.py
python3 -B -m show.seed --demo
```

演示在临时目录启用三个环回 HTTP 服务，实际完成校音、送拍、收件、办理、查回与散场。输出包括公共声音、分席原执和散场件。单独启用服务时，在工程根目录准备样例账册，再在独立终端启动各端。

```sh
python3 -B -m show.seed --db live.sqlite3
python3 -B -m show.live_api --db live.sqlite3 --port 8121
python3 -B -m monitor.api --db monitor.sqlite3 --port 8122
python3 -B -m archive.api --db archive.sqlite3 --live-db live.sqlite3 --monitor-db monitor.sqlite3 --port 8123
```

`--port 0` 由系统分配空闲端口。服务就绪时在标准输出打印 `port`。样例为 `samples/lecture.json`，可用 `show.seed --db live.sqlite3 --sample samples/lecture.json` 指定。初始化补种房间、缺席绑定和准备态缺少的校音记录。配套校音幅值按实际绑定入账。原绑定、原校音及现场进度保留。自定义样例可准备另一场讲座。开讲走 HTTP 入口。房间与混音用同一 SQLite 文件，耳返和散场分别使用独立文件。归档端通过房间停收操作固定边界，并读取公共及耳返账中的既成事实。

## 请求约定

POST 采用 JSON 对象，GET 用查询参数。`room`、`microphone`、`opening_id`、`request_id`、`seal_id` 都是长度至多 128 的非空字符串。席位 `A` 是甲，`B` 是乙。拍号为从 1 起的整数。幅值为合成音量整数刻度。0 是有效到件，`null`、布尔值和小数拒绝。`background` 保留为背景源名。请求体限 1 MiB。

| 服务与入口 | 请求字段 | 成功或等待结果 |
| --- | --- | --- |
| 房间 `POST /configure` | `room`, `seat`, `microphone` | 当前绑定。准备期同一绑定可重复确认。 |
| 房间 `POST /soundcheck` | `room`, `microphone`, `value` | 绑定席位、具名幅值和 `passed`。准备期同一席可重新校音。 |
| 房间 `POST /open` | `room`, `opening_id` | `open` 与冻结的 `bindings`。开讲期间同号复查返回相同映射。 |
| 房间 `POST /submit` | `room`, `beat`, `source`, `value` | 入账来源、幅值、出处和 `ready`。同来源同值可确认，换值冲突。 |
| 房间 `POST /dispatch` | `room`, `beat` | `dispatched`，附 `public` 和 `frame`。未齐返回 202 `waiting_sources`，齐备后同拍重取原结果。 |
| 房间 `GET /public` | `room`, `beat` | 原公共拍，包含实际背景、话筒总和、实际声音、当拍有声标志及出处。 |
| 耳返 `POST /receive` | `room`, `frame`，可加 `beat` | `received`。`frame` 是送拍答复中可独立交递的对象。若显式提供外层 `beat`，它须与材料一致。 |
| 耳返 `POST /play` | `room`, `seat`, `beat`, `request_id`, `action` | `action` 为 `play` 或 `skip`。实播得到 `played`、背景、别席麦贡献、实际声音、出处及 `play_seq`。跳过得到 `skipped` 办理结果。当前拍未收时返回 202 `waiting`，可重试。 |
| 耳返 `GET /receipt` | `room`, `seat`, `request_id` | 原播放或跳过结果。查询与同号同参重投均复领原结果。 |
| 散场 `POST /seal` | `room`, `seal_id` | 202 `pending` 附欠项，或 `sealed` 附固定 `record`。同散场号绑定一个房间。 |
| 散场 `GET /review` | `seal_id`, `track` | `track` 为 `public`、`A` 或 `B`，返回该声道的 `items`。 |

响应 `status` 为业务状态或错误码。400 表示字段或材料不合法，404 表示房间、话筒、公共拍、原执、散场件或接口未知，409 表示业务冲突。典型冲突包括 `not_calibrated`、`binding_frozen`、`input_conflict`、`intake_stopped`、`frame_conflict`、`out_of_order`、`request_conflict` 和 `seal_conflict`。503 `ledger_unavailable` 表示账册暂不可用。查询缺失的原执和散场件不产生记录。

完整办理一拍时，向 `/submit` 分别提交背景和两麦，向 `/dispatch` 取得并固定公共声音及耳返材料，把 `frame` 交给 `/receive`。然后同一拍可以在甲席播放、乙席跳过，或由两席分别办理。各席从拍 1 独立按序前进。未来拍可先收，办理须等待本席当前拍。若播放提交后失答，用原席、原拍、原请求号和原动作重投。

## 音量与归档

公共声音等于两支麦的原值相加再加实际背景。任一麦非零，或首次送拍时紧邻前一公共拍已固定且当拍有原麦声，背景就减半。两路反相抵消时仍分别判断有声。首次送拍时紧邻前拍尚未公播则按无前态计算。迟补前拍后，已固定的公共结果继续按原拍查读。

耳返只采用对席的话筒值。当前拍对席有声，或本席上一实际播放有对席话音时，实际背景减半。空实播历史视为静音。跳过和重领保持上一实播事实，实际播放的静音会把下一次所用的话音标志置零。奇数半幅向零截断。有声幅值允许为负数，混音直接相加。

例如背景 100、甲说 30、乙静音的首拍，听众听 80，甲听 100，乙听 80。下一拍仅乙说 20 时，若甲播放该拍，则听 70，下一静音拍听 50。若甲跳过乙发言拍，则下一静音拍听 100。已收拍在房间服务停下后仍可独立办理。

第一次 `/seal` 固定当时已齐备的源拍，停止新增源输入。尚未送出的齐备拍仍可结清。导播在停收前补齐后续正式拍之前的源缺口。未齐尾部材料不进入成件。每个正式拍须有固定公播和两个席位各自的播放或跳过终局，欠项由同号查询式重试返回。成件后公共列表按房间拍号排列，个人复听按实播号排列，保留原拍和真实出处。跳过只用于核收。
