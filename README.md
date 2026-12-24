# muzbot-rss-public

两份 RSS 生成器：境外科技和社区资讯，以及 IT 之家最新资讯和 24 小时热榜。此仓库不包含正在使用的订阅地址、Gist ID、写入凭据或已生成的订阅文件。

## 本地预览

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r overseas-feed/requirements.txt
docker compose -f docker-compose.rsshub.yml up -d
curl --retry 20 --retry-delay 3 --retry-all-errors --fail --silent http://127.0.0.1:1200/healthz
python scripts/fetch_x.py --config overseas-feed/config.yaml --out out/x_posts.json
python overseas-feed/generate_feed.py --x-json out/x_posts.json --out out/overseas.xml --skip-translate
python ithome-feed/generate_feed.py --out out/ithome.xml --skip-translate
python scripts/push_gist.py --feed overseas --file out/overseas.xml --dry-run
python scripts/push_gist.py --feed ithome --file out/ithome.xml --dry-run
```

Actions 的 **RSS preview** 是手动试跑。它不使用 secrets，不写入 Gist，也不上传 RSS 文件。试跑禁用翻译来隔离数据源问题；本地生成时可去掉 `--skip-translate`。

部署时分别配置 `OVERSEAS_GIST_ID`、`ITHOME_GIST_ID` 和具有 Gist 写权限的 `RSS_GIST_TOKEN`。在 GitHub Actions 中应将它们保存在 Secrets 内，不写入仓库、命令行或日志。没有配置 ID 时发布脚本会拒绝写入。定时工作流每半小时触发一次；仅在仓库变量 `RSS_PUBLISH_ENABLED` 为 `true` 且两份 feed 都通过校验时写入。配置和首次实际推送验证完成前，该变量应保持未设置。维护时可显式选择 `publish_once` 手动发布一次。Gist 发布步骤不打印响应正文、目标或凭据。

### Offline translation

GitHub Actions uses the [Argos English-to-Chinese package 1.9](https://github.com/argosopentech/argospm-index)
with CTranslate2 and SentencePiece. The archive is checked against a pinned SHA-256;
the model runs on the runner and feed text is not sent to a translation API.
The original [OPUS-MT model](https://aclanthology.org/2020.eamt-1.61/) is by
Jörg Tiedemann and Santhosh Thottingal, licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

### 发布时的上游故障告警

从首次发现拉取失败开始计时，连续满 72 小时仍不可用才让发布任务失败。成功一次就清除对应记录。计时使用 GitHub Actions 缓存，按实际经过的时间计算。首次部署或缓存被清除后从下一次失败重新计时。

- 生活类订阅分别计时。失败的源保留旧 XML，其他源照常发布。什么值得买有新鲜有效的文章但没有符合筛选条件的内容时，保留旧 XML，不计为故障。
- 境外和 IT 之家共用一个发布计时器。必要的聚合源、IT 之家热榜或最新资讯暂不可用时，两份 XML 一起保留，直到能重新生成完整的一对。
- 手动预览即时反馈抓取问题，不修改计时。发布凭据、翻译质量、输出格式、写入和回读校验异常仍立即报错。
