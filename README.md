# 社区广播剧节双出口试听服务

文化站的声音编辑从交接单录入逐拍内容并冻结稿件，然后按原拍选出先导摘录。发行值班员为网页和移动台办理试听。移动台领单后可离线播放，首演值班员按指定稿解禁，并按核对号领取两个出口的公开记录。

## 运行

使用 Python 3.11 标准库。两个服务分别使用独立的 SQLite 文件，在 `127.0.0.1` 上监听。请在项目根目录执行正常回归。

```sh
python3 -B check_project.py
```

指定场景的独立演示会启动真实本机 HTTP 服务、使用测试临时库，并在业务断言后打印 `POINTWISE_SCENARIO`。断言失败会返回非零退出码。

```sh
python3 -B -m unittest tests.test_teaser_settlement.SettlementTests.test_played_reply_lost tests.test_teaser_settlement.SettlementTests.test_late_play_after_unused tests.test_premiere.PremiereTests.test_open_after_premiere
```

手工调用时可在各自终端启动服务。重复启动会保留原库，只在发行库补入缺失的缺省场次及其指定稿引用。使用 `--defaults` 可指定相同格式的场次样例。

```sh
python3 -B -m publish.web_service --db web.sqlite3 --port 8401 --mobile-url http://127.0.0.1:8402
python3 -B -m listen.mobile_service --db mobile.sqlite3 --port 8402 --web-url http://127.0.0.1:8401
```

## 请求与结果

所有接口使用 `POST` 和 JSON 对象。调用方提供的标识长度为 1 到 80，首字符为 ASCII 字母或数字，其余还可使用点、下划线和短横线。样例中的 `morning` 和 `evening` 均指定 `R1`。它们的录音要由编辑提交冻结。通过环回地址发出请求的值班端属于同一受信运行环境，两个服务之间用配置的对方地址核实原件和终局。

| 服务 | 路径 | 请求字段 | 结果 |
| --- | --- | --- | --- |
| 发行 | `/session` | `session` | `premiere_revision` 与当前解禁的 `premiere_frozen_id`，解禁前为空 |
| 发行 | `/freeze` | `session, revision, beats` | `session, revision, frozen_id, length`。`beats` 为 `index, text` 对象数组 |
| 发行 | `/preview` | `session, revision, start, end` | 校样。包括 `excerpt_id, session, revision, frozen_id, start, end, beats` |
| 发行 | `/excerpt` | `session, excerpt_id` | 原样读取校样 |
| 发行 | `/catalog` | `session` | `excerpts` 中列出本场校样 |
| 发行 | `/offer` | `session, excerpt_id, channel, request_id` | `channel` 为 `web` 或 `mobile`。结果为 `public`、`issued`、`pending` 或 `refused` |
| 发行 | `/status` | `session, request_id` | 按原号查发行状态并续办待核单。已发移动单另带 `mobile_status` 及可用终局 |
| 发行 | `/public` | `session, request_id` | 读取已公开网页内容及网页原执。待核或拒绝时无公开内容 |
| 发行 | `/permit` | `session, permit_id` | 供移动台核实的原 `permit` 和 `proof` |
| 发行 | `/mobile-outcome` | `session, outcome` | 核收已查实的移动终局，返回 `accepted` 及该终局 |
| 发行 | `/receipt` | `session, receipt` | 核对并复核收可归属的正式原执。移动原执可先通过终局补报核收 |
| 发行 | `/premiere` | `session, frozen_id` | 以本场指定冻结稿解禁，重复办理可原样领取 |
| 发行 | `/book` | `session, book_id` | 冻结时已核收的 `public` 原执和单列 `pending` 项。原核对号返回原快照 |
| 移动 | `/pickup` | `permit, proof` | 点收发行原件，返回 `picked` 及凭据号。`proof` 为原校样 |
| 移动 | `/play` | `session, permit_id, request_id` | `played`、原内容和原执。按原播放号可复领 |
| 移动 | `/settle` | `session, permit_id` | `played`、`unused` 或 `pending`。凭据经核实后可在点收前结清 |
| 移动 | `/outcome` | `session, permit_id` | 读取实播或未播终局，未查实为 `pending` |
| 移动 | `/report` | `session, permit_id` | 把已提交终局回传发行端，失答可同参补报 |
| 移动 | `/playbacks` | `session` | 返回本地已提交的 `receipts`，含原区间和实际交付的原拍 |

网页发行返回 `receipt`，移动发行返回 `permit` 和 `proof`。原执带出口、原发行号、冻结稿、原区间和原内容。移动实播原执另带凭据号与播放请求号。未播终局带原凭据和结清号。正常业务判定使用 HTTP 200 和 `status`。字段或原区间错误为 400，未知场次、原件或请求号为 404，身份冲突、同号异参、不可播放或无有效终局为 409，暂时不可访问的库或服务为 503。`settle` 在无法核实原单或完成当地事务时返回 `pending`。发行号及播放号各自在场次内有效，未被正式受理的播放调用可以重试。`book` 中的公开原执按原执号排序，待核项按发行请求号排序。

## 固定样例与计算

`samples/festival.json` 给出两场的缺省配置与固定四拍。`freeze` 接受从 0 连续编号的非空原稿，`preview` 按整数半开区间截取并保留原编号。首演前，两个出口合起来必须保留至少一拍。发行端先合并已知公开区间和候选摘录，完整覆盖则拒绝。只有计入可兑现的已发凭据才会完整覆盖时，申请待核。重叠原拍只计一次。A=[0,2) 与 B=[1,3) 合起来公开原拍 0、1、2，A 与 C=[2,4) 合起来则公开四拍。

已点收的 A 可在发行端断联后首播。用 `/report` 核收实播终局后，`/status` 会按原号把 C 判为拒绝，已开放的 B 始终可读。若另一轮在 A 首播前完成未播结清，则回传结清后可按原号开放 C，旧 A 此后仍不能首次播放。移动实播和结清在当地 SQLite 提交，重开仍可复领。网页公开与网页原执一起写入发行库。核对清单体现发行库核收时点的事实，后续补报进入新核对号。首演只作用于指定场次，新号从同一发行入口办理。
