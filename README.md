# A股环境看板

盘后 / 盘中市场环境快照：涨跌分布、涨停梯队、两市成交额与 20 日均额对比、两融余额、行业成交重心、固定规则风险提示。

## 架构（免费路线：云端采集 + Pages 托管）

```
GitHub Actions（cron：工作日 09:00–15:59 北京时间，每 5 分钟）
  └─ scripts/collect.py              仅 Python 标准库，抓取腾讯行情 + 东方财富公开接口
       └─ scripts/validate_snapshot.py   数据契约校验
            └─ 提交 web/data/** 变更，并把 web/ 部署到 GitHub Pages
```

- 线上页面：https://allenkang123.github.io/ashare-env-board/
- 数据地址：https://allenkang123.github.io/ashare-env-board/data/latest.json
- 前端为单文件 `web/index.html`，无外部依赖，每 60 秒带防缓存参数轮询 `data/latest.json`。
- 不需要本地电脑开机，也不需要任何账号或密钥；工作流使用仓库自带的 `GITHUB_TOKEN`。

## 数据文件

| 路径 | 说明 |
| --- | --- |
| `web/data/latest.json` | 每次采集覆盖写入，前端读取 |
| `web/data/daily/YYYY-MM-DD.json` | 收盘定稿归档 |
| `web/data/history/turnover.json` | 两市成交额滚动历史，用于较上日与 20 日均额 |

## 本地运行

```bash
python scripts/collect.py            # 采集一次，写入 web/data/
python scripts/validate_snapshot.py  # 校验数据契约
python scripts/serve.py              # 本地预览 web/
```

## 口径说明

- 缺测显示“—”，不补零、不延用上日值；采集关键失败时非零退出，不覆盖旧快照。
- 免费源不含逐股“涨停原因”等 iFinD 独有字段，页面该列显示“—”。
- 指数快照来自腾讯行情；涨停/炸板/跌停池、全市场快照、两融余额来自东方财富公开接口；东财全市场限流时自动降级为腾讯排行（不含科创板与行业数据，页面会标注）。
- 仅整理公开数据，不构成投资建议。

## 鸿蒙 NEXT 客户端

`app/harmony/` 为 ArkWeb 壳工程（bundleName `com.allen.ashareenv`），内置同一份 `web/index.html` 与快照，原生层每 60 秒拉取线上 `latest.json` 校验后推送给页面。构建与签名见 `app/harmony/README.md`。
