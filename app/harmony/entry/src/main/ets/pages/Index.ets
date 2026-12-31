import { webview } from '@kit.ArkWeb';
import { preferences } from '@kit.ArkData';
import { http } from '@kit.NetworkKit';
import { common } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { hilog } from '@kit.PerformanceAnalysisKit';

// 线上数据地址（WorkBuddy 应用发布托管，需保留 sharecode；若换 CDN/对象存储在此替换）
const DATA_URL = 'https://ashare-env-board.app.workbuddy.host/data/latest.json?sharecode=B7WQYZF4OR';
const PREFS_NAME = 'env_board';
const KEY_SNAPSHOT = 'snapshot';
const REFRESH_MS = 60000;
const DOMAIN = 0x0001;
const TAG = 'AStockEnv';

@Entry
@Component
struct Index {
  controller: webview.WebviewController = new webview.WebviewController();
  @State snapshot: string = '';
  private latestJson: string = '';
  private httpReq: http.HttpRequest | null = null;
  private timerId: number = -1;

  aboutToAppear(): void {
    const cached = this.loadSnapshot();
    const bundled = this.loadBundledSnapshot();
    const cachedOk = this.isValidSnapshot(cached);
    const bundledOk = this.isValidSnapshot(bundled);
    if (cachedOk && bundledOk) {
      // 以 fetched_ts 较新者为准，避免旧缓存覆盖新内置快照
      this.snapshot = this.snapshotTs(cached) >= this.snapshotTs(bundled) ? cached : bundled;
    } else if (cachedOk) {
      this.snapshot = cached;
    } else if (bundledOk) {
      this.snapshot = bundled;
    } else {
      this.snapshot = '';
    }
    this.latestJson = this.snapshot;
    this.refreshSnapshot();
    this.timerId = setInterval(() => {
      this.refreshSnapshot();
    }, REFRESH_MS);
  }

  aboutToDisappear(): void {
    if (this.timerId >= 0) {
      clearInterval(this.timerId);
      this.timerId = -1;
    }
    if (this.httpReq !== null) {
      this.httpReq.destroy();
      this.httpReq = null;
    }
  }

  private context(): common.UIAbilityContext {
    return this.getUIContext().getHostContext() as common.UIAbilityContext;
  }

  private isValidSnapshot(text: string): boolean {
    if (!text || text.length < 2) {
      return false;
    }
    try {
      const obj = JSON.parse(text) as Record<string, Object>;
      return obj !== null && typeof obj === 'object' && typeof obj.as_of === 'string';
    } catch (e) {
      return false;
    }
  }

  private snapshotTs(text: string): number {
    try {
      const obj = JSON.parse(text) as Record<string, Object>;
      const ts = Number(obj.fetched_ts);
      return Number.isFinite(ts) ? ts : 0;
    } catch (e) {
      return 0;
    }
  }

  private dataUrlWithCacheBust(): string {
    const sep = DATA_URL.indexOf('?') >= 0 ? '&' : '?';
    return DATA_URL + sep + 't=' + Date.now();
  }

  private loadSnapshot(): string {
    try {
      const prefs = preferences.getPreferencesSync(this.context(), { name: PREFS_NAME });
      const value = prefs.getSync(KEY_SNAPSHOT, '');
      return typeof value === 'string' ? value : '';
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'loadSnapshot failed: %{public}s', JSON.stringify(e));
      return '';
    }
  }

  private loadBundledSnapshot(): string {
    try {
      const bytes = this.context().resourceManager.getRawFileContentSync('latest.json');
      return util.TextDecoder.create('utf-8').decodeToString(bytes);
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'loadBundledSnapshot failed: %{public}s', JSON.stringify(e));
      return '';
    }
  }

  private pushSnapshot(json: string): void {
    if (!json) {
      return;
    }
    try {
      this.controller.runJavaScript('window.__applySnapshot && window.__applySnapshot(' + json + ')');
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'pushSnapshot failed: %{public}s', JSON.stringify(e));
    }
  }

  private async refreshSnapshot(): Promise<void> {
    try {
      if (this.httpReq === null) {
        this.httpReq = http.createHttp();
      }
      const resp = await this.httpReq.request(this.dataUrlWithCacheBust(), {
        method: http.RequestMethod.GET,
        header: { 'Cache-Control': 'no-cache' },
        expectDataType: http.HttpDataType.STRING,
        connectTimeout: 10000,
        readTimeout: 10000
      });
      if (resp.responseCode === 200 && typeof resp.result === 'string' && this.isValidSnapshot(resp.result)) {
        this.latestJson = resp.result;
        try {
          const prefs = preferences.getPreferencesSync(this.context(), { name: PREFS_NAME });
          prefs.putSync(KEY_SNAPSHOT, resp.result);
          await prefs.flush();
        } catch (e) {
          hilog.warn(DOMAIN, TAG, 'saveSnapshot failed: %{public}s', JSON.stringify(e));
        }
        this.pushSnapshot(resp.result);
      }
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'refreshSnapshot failed: %{public}s', JSON.stringify(e));
    }
  }

  private bootstrap(): string {
    const snapshot = this.isValidSnapshot(this.snapshot) ? this.snapshot : 'null';
    return `window.__NATIVE__=true;window.__DATA_URL__=${JSON.stringify(DATA_URL)};window.__SNAPSHOT__=${snapshot};`;
  }

  build() {
    Column() {
      Web({ src: $rawfile('index.html'), controller: this.controller })
        .javaScriptAccess(true)
        .domStorageAccess(true)
        .javaScriptOnDocumentStart([{ script: this.bootstrap(), scriptRules: ['*'] }])
        .onPageEnd(() => {
          this.pushSnapshot(this.latestJson);
        })
        .width('100%')
        .height('100%')
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#f4f6f9')
  }
}
