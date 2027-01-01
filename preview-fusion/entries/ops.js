import '../shared/utils.js';
import '../shared/site-nav.js';
import '../ops/format.js';
import '../ops/network.js';
import '../ops/app.js';

// 模块脚本在 HTML 解析后执行，统一由页面入口启动运维监控面板。
globalThis.JFFLOpsApp.init();
