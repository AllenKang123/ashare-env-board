# A股环境看板 · 鸿蒙 NEXT 客户端（ArkTS + ArkWeb）

当前为 **M1 骨架**：用 DevEco Studio 的 ArkTS 工程承载同一份 `web/index.html`（ArkWeb 组件加载 rawfile），
数据从固定地址的 `latest.json` 拉取，并把最近一次快照缓存到本地 `preferences`，断网也能看上次数据。

## 目录

```
app/harmony/
├─ AppScope/                        应用级配置（bundleName、版本、图标、名称）
├─ entry/src/main/
│  ├─ module.json5                  入口模块配置（EntryAbility、INTERNET 权限）
│  ├─ ets/entryability/EntryAbility.ets
│  ├─ ets/pages/Index.ets           ArkWeb 壳：注入 DATA_URL 与离线快照、缓存最新 JSON
│  └─ resources/
│     ├─ base/{element,media,profile}/
│     └─ rawfile/index.html         由 scripts/sync_web.py 从 web/index.html 同步
├─ scripts/sync_web.py              同步 H5（改完 web/ 后执行一次）
├─ build-profile.json5 / oh-package.json5 / hvigorfile.ts / hvigor/
```

## 本机环境与编译验证（已验证通过）

- DevEco Studio：`F:\huawei\DevEco Studio`（版本 26.0.1，hvigor 6.26.22，modelVersion `6.0.0`）。
- 内置 HarmonyOS SDK：`F:\huawei\DevEco Studio\sdk`（HarmonyOS 26.0.1 / API 26）。
- 工程配置：`targetSdkVersion: "26.0.1"`（API 26 起版本号不带 `(26)` 括号后缀），`compatibleSdkVersion: "5.0.0(12)"`。
- 包名（bundleName）：`com.allen.ashareenv`（上架前如需调整，在 `AppScope/app.json5` 修改）。
- 已通过命令行完整编译，产物：`entry/build/default/outputs/default/entry-default-unsigned.hap`（未签名包，不能直接装到真机）。

命令行复现编译（Git Bash）：

```bash
export DEVECO_SDK_HOME='F:\huawei\DevEco Studio\sdk'
export JAVA_HOME='F:\huawei\DevEco Studio\jbr'
export PATH="/f/huawei/DevEco Studio/tools/node:/f/huawei/DevEco Studio/jbr/bin:$PATH"
cd app/harmony
node "F:\huawei\DevEco Studio\tools\hvigor\bin\hvigorw.js" \
  --mode module -p module=entry@default -p product=default assembleHap --no-daemon
```

## 运行步骤（DevEco 图形界面）

1. 改数据地址（可选）：打开 `entry/src/main/ets/pages/Index.ets`，把 `DATA_URL` 改成国内 CDN / 对象存储上的
   `latest.json` 地址。未配置有效地址前，App 会自动使用内置兜底快照 `rawfile/latest.json` 或本地缓存快照，首屏不会白屏。
2. 同步 H5 与兜底快照（改过 `web/index.html` 或跑过采集脚本后执行）：
   `python app/harmony/scripts/sync_web.py`（会同时复制 `index.html` 和 `latest.json`）。
3. DevEco Studio → `File > Open` 选择 `app/harmony` 目录，等待 Sync 完成（若提示 SDK 路径，选 `F:\huawei\DevEco Studio\sdk`）。
4. 签名：`File > Project Structure > Signing Configs` → 勾选 `Automatically generate signature`（需登录华为账号）。
   也可以在 DevEco 里直接点运行，DevEco 会自动处理调试签名。
5. 在 `Tools > Device Manager` 启动一个手机模拟器（或连接已开启 USB 调试的 HarmonyOS NEXT 真机），点击 Run `entry`。

> 离线数据优先级：远端拉取成功写入 `preferences` 缓存 → 下次启动优先读缓存 → 无缓存时用 `rawfile/latest.json` 兜底。

## 功能路线图

| 阶段 | 内容 | 技术要点 |
|---|---|---|
| M1（已完成骨架） | 看板展示 + 离线快照 | ArkWeb 加载 rawfile H5；`javaScriptOnDocumentStart` 注入 `DATA_URL` 与 `__SNAPSHOT__`；`preferences` 缓存最近 JSON |
| M2 | 自选股（原生页） | ArkUI 列表 + `preferences` 存代码；`@kit.NetworkKit` 批量请求腾讯行情（一次请求多只） |
| M3 | 桌面服务卡片 | `FormExtensionAbility` + 2x2 静态卡片（ArkTS 卡片），展示情绪/涨停/成交；`formBindingData` 更新 |
| M4 | 预警推送 | Push Kit：AGC 开通推送 → 客户端 `pushService.getToken()` 上报 → 服务端在 `flags` 触发时调用 Push REST API |
| M5 | 上架 | 软著、App 备案、隐私政策、华为应用市场提审 |

## 上架合规清单（华为应用市场）

- 华为开发者账号（个人或企业；企业主体更易过审）。
- 软件著作权证书（个人可申请，周期约 1–2 个月，可加急）。
- **App 备案**（工信部要求，2024 年起新上架应用需完成备案，通过接入服务商/云厂商提交）。
- 隐私政策与用户协议：本 App 不采集个人信息、不申请设备标识类权限，仅使用网络权限；页面已带免责声明。
- 内容合规：仅整理公开行情数据，不荐股、不预测、不提供交易功能；数据来源在页面底部标注。
- 审核注意：**纯 H5 套壳应用容易被要求补充原生能力**。本项目后续的自选股、服务卡片、推送均为原生实现，
  建议 M2–M3 完成后再提审；提审时在"应用功能说明"里写明含原生服务卡片与自选管理。
- 权限声明：`ohos.permission.INTERNET`（仅此一项）。
