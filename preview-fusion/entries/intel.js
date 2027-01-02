import '../shared/utils.js';
import '../shared/site-nav.js';
import '../scoring/archive.js';
import '../scoring/store.js';
import '../intel/scoring-compact.js';
import '../intel/compiler.js';
import '../intel/app.js';

// 模块脚本在 HTML 解析后执行，统一由页面入口启动情报站。
globalThis.JFFLIntelApp.init();
