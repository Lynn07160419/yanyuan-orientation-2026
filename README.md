# 燕园逐迹·社启新章

2026 年社会学系迎新定向越野的独立游戏网站。旧项目只作为视觉参考，本目录内的新站不依赖外部 CDN，也不会修改旧站。

玩家用手机完成登录、服务器计时、观察题判答、合照上传、剧情排序、NPC/游戏进度和终点检查；线上工作人员端只保留合照审核；游戏/NPC 成绩以纸质手册盖章为准，由总控补录并负责纠错、结果发布、导出与照片追认清理。

## 已实现

- 6 个必过点、3 个隐藏点；观察题答对后开放合照上传，上传成功后才解锁剧情。
- 6 段剧情按队伍稳定打乱，刷新不会变序；剧情卡不单独突出段首第一个字。
- 题目可嵌入一张或多张本地图：卡片内显示缩略图，点击后进入支持翻页与缩放的大图查看器。
- 私有照片目录、手机端压缩、服务端重编码与 EXIF/GPS 清除。
- 合照按最早上传时间自动派单；每名审核员同时只处理 1 张，可暂停接单，离线 3 分钟自动释放；支持 2 分钟超时标记、通过与固定原因驳回。
- 6 个游戏/NPC 使用线下盖章；总控按纸面记录为每队每项补录一次 1 分或 2 分。
- NPC 身份提示：系衫；“这里有社会吗？”—“有人就有！”。
- 服务器起止计时、12:00 截止、任一题答错后全队统一冷却 15 秒、36 分计分与并列排名。
- 弱网照片 IndexedDB 待传队列、幂等写入；同队可在微信和浏览器保留多个会话，已提交状态以服务器上的队伍记录为准，活动规则仍建议由队长统一提交。
- 总控内部排名、队伍详情、计时/分数补录、盖章成绩纠错、CSV 导入导出和审计日志。
- 总控可为一支指定测试队临时开启 15–120 分钟现场测试窗口；它不改变正式活动时间，支持自动到期、立即关闭和留痕清空该队测试记录。
- 赛后公开脱敏榜单、成员追认、宣传候选选择与 7 天后自动照片清理。

## 本地启动

要求 Python 3.9+。

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config/event.example.json config/event.local.json
# 编辑 config/event.local.json，填写真实答案、审核岗位码和密钥
.venv/bin/python manage.py init-db
.venv/bin/python manage.py import-roster examples/teams-demo.csv
.venv/bin/python app.py
```

打开 `http://127.0.0.1:8016/`。玩家、工作人员、总控和演练测试入口分别是 `/`、`/staff`、`/admin`、`/test`，健康检查是 `/healthz`。测试入口只在 `testing_mode=true` 时存在，使用私有配置中的独立测试通道码登录。

当前工作区已有一份被 `.gitignore` 排除的本地演练配置和演练数据库；正式上线前必须更换其中所有密钥与审核岗位码，并把 `testing_mode` 改为 `false`。正式配置下如需短时实地验证，应在总控台使用“现场测试窗口”，不要临时修改活动起止时间或重新打开完整演练模式。

## 数据与配置

- `config/event.local.json`：私有活动配置，包含答案与审核岗位码，不提交。
- `config/event.test.json`：只用于自动化测试和并发演练，所有答案与口令均为虚构值。
- `data/orientation-2026.sqlite3`：SQLite WAL 数据库，不提交。
- `data/uploads/`：受保护照片，不位于公开静态目录。
- `examples/teams-demo.csv`：分组表格式示例，成员用 `|` 分隔，第一位为队长姓名；玩家以队长姓名和队长学号登录。
- `examples/consents-demo.csv`：赛后成员追认格式示例。

真实分组表、手机号、学号、照片、`.env` 和本地配置均已被忽略。公开榜单只返回队名、完成状态、总分和用时。

### 题目附图配置

题图统一放在 `static/assets/questions/`，不使用外部图床。点位或游戏配置可选填 `images`；未配置图片的题目不会出现空白占位。每张图都必须填写供读屏与加载失败时使用的 `alt` 文字：

```json
"images": [{
  "src": "/static/assets/questions/m6-cai-yuanpei-clue-original.jpg",
  "caption": "地点示意图 · 请查看大图",
  "fit": "contain"
}]
```

`alt` 为可选的读屏替代文字；不填写时图片按装饰图处理。`fit` 可填写 `contain`（完整显示，适合线索图）或 `cover`（裁切铺满）。服务启动时会拒绝远程地址、目录越界或不存在的题图文件，避免现场出现失效图和外部网络依赖。

## 常用命令

```bash
.venv/bin/pytest
.venv/bin/python -m scripts.rehearsal_load
.venv/bin/python manage.py backup
.venv/bin/python manage.py print-qr-urls https://orientation.example.edu
.venv/bin/python manage.py cleanup-photos
```

详细上线、断网和赛后流程见 [上线与现场手册](./上线与现场手册.md)；测试人员应按 [测试人员验收与排障手册](./测试人员验收与排障.md) 逐项记录。生产服务示例位于 `deploy/`。

## 本次交付验证

- 自动化测试：52 项全部通过，覆盖判答与全局冷却、幂等计分、权限、排名、截止、现场测试窗口与定向清空、纠错、照片清理、题图安全和完整主流程。
- 并发演练：一次性演练库覆盖 10 队、3 名审核员、6 份纸面盖章表的总控补录和 100 张照片；10 队均完赛，100 张照片均完成审核，无重复补录或数据库锁错误。
- 界面检查：已在本地 Chromium 的 360px、390px 手机宽度和 1280px 工作人员桌面宽度检查核心流程、刷新恢复、图片上传与横向溢出。

活动前仍需在真实 iPhone 微信/Safari、Android 微信/Chrome 和现场网络环境完成实体设备验收；本地浏览器检查不能替代该项。

## 技术结构

Flask + Gunicorn 提供单体 HTTPS 服务；SQLite 采用 WAL、外键、短事务和写入忙等待。前端为无构建依赖的移动优先单页应用，刷新后从服务端恢复状态。所有关键写请求都带操作编号，弱网重试不会重复加分。
