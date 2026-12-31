(function (root) {
  const labels = {
    'Pass Yds': ['传球', '传球码数', '每码'],
    'Pass TD': ['传球', '传球达阵', '每次'],
    'Pass 400+ Bonus': ['传球', '传球满400码', '每场'],
    'Pass 2PT': ['传球', '两分转换传球', '每次'],
    'Pass INT': ['传球', '传球被抄截', '每次'],
    'QB Sacked': ['传球', '四分卫被擒杀', '每次'],
    'Rush Yds (RB)': ['冲球', '跑卫冲球码数', '每码'],
    'Rush Yds (Other)': ['冲球', '其他位置冲球码数', '每码'],
    'Rush TD': ['冲球', '冲球达阵', '每次'],
    'Rush 2PT': ['冲球', '两分转换冲球', '每次'],
    'Rec Yds': ['接球', '接球码数', '每码'],
    'Rec TD': ['接球', '接球达阵', '每次'],
    'Rec 2PT': ['接球', '两分转换接球', '每次'],
    'Reception (PPR)': ['接球', '接球次数', '每次'],
    'Rec 200+ Bonus': ['接球', '接球满200码', '每场'],
    'Fumble Rec TD': ['掉球', '捡回掉球达阵', '每次'],
    Fumble: ['掉球', '掉球', '每次'],
    'Fumble Lost': ['掉球', '丢失球权', '每次'],
    'PAT Made': ['踢球', '附加分命中', '每次'],
    'PAT Missed': ['踢球', '附加分未中', '每次'],
    'FG Missed': ['踢球', '射门未中', '每次'],
    'FG Made (0-39 yds)': ['踢球', '0–39码射门命中', '每次'],
    'FG Made (40-49 yds)': ['踢球', '40–49码射门命中', '每次'],
    'FG Made (50-59 yds)': ['踢球', '50–59码射门命中', '每次'],
    'FG Made (60+ yds)': ['踢球', '60码以上射门命中', '每次'],
    'Solo Tackles': ['个人防守 IDP', '独立擒抱', '每次'],
    'Assisted Tackles': ['个人防守 IDP', '协助擒抱', '每次'],
    'Total Tackles': ['个人防守 IDP', '总擒抱', '每次'],
    Sacks: ['个人防守 IDP', '擒杀', '每次'],
    'Passes Defended': ['个人防守 IDP', '破坏传球', '每次'],
    'Def INT': ['个人防守 IDP', '抄截', '每次'],
    'Forced Fumble': ['个人防守 IDP', '制造掉球', '每次'],
    'Fumble Rec': ['个人防守 IDP', '捡回掉球', '每次'],
    Safety: ['个人防守 IDP', '安全分', '每次'],
    'Blocked Kick': ['个人防守 IDP', '封堵踢球', '每次'],
    'INT Return TD': ['个人防守 IDP', '抄截回攻达阵', '每次'],
    'Fumble Return TD': ['个人防守 IDP', '掉球回攻达阵', '每次'],
    'Def 2PT Return': ['个人防守 IDP', '两分回攻', '每次'],
    'Def 1PT Safety': ['个人防守 IDP', '一分安全分', '每次'],
    'D/ST Sacks': ['团队防守 D/ST', '擒杀', '每次'],
    'D/ST Def INT': ['团队防守 D/ST', '抄截', '每次'],
    'D/ST Forced Fumble': ['团队防守 D/ST', '制造掉球', '每次'],
    'D/ST Fumble Rec': ['团队防守 D/ST', '捡回掉球', '每次'],
    'D/ST Safety': ['团队防守 D/ST', '安全分', '每次'],
    'D/ST Blocked Kick': ['团队防守 D/ST', '封堵踢球', '每次'],
    'Blocked Kick Return TD': ['特勤组', '封堵回攻达阵', '每次'],
    'KR TD': ['特勤组', '开球回攻达阵', '每次'],
    'PR TD': ['特勤组', '弃踢回攻达阵', '每次'],
    'Kickoff Return Yds': ['特勤组', '开球回攻码数', '每码'],
    'Punt Return Yds': ['特勤组', '弃踢回攻码数', '每码'],
    'D/ST Def 2PT Return': ['团队防守 D/ST', '两分回攻', '每次'],
    'D/ST Def 1PT Safety': ['团队防守 D/ST', '一分安全分', '每次'],
    'D/ST 0 Pts Allowed': ['团队防守 D/ST', '失分 0', '每场'],
    'D/ST 1-6 Pts Allowed': ['团队防守 D/ST', '失分 1-6', '每场'],
    'D/ST 7-13 Pts Allowed': ['团队防守 D/ST', '失分 7-13', '每场'],
    'D/ST 14-17 Pts Allowed': ['团队防守 D/ST', '失分 14-17', '每场'],
    'D/ST 18-27 Pts Allowed': ['团队防守 D/ST', '失分 18-27', '每场'],
    'D/ST 28-34 Pts Allowed': ['团队防守 D/ST', '失分 28-34', '每场'],
    'D/ST 35-45 Pts Allowed': ['团队防守 D/ST', '失分 35-45', '每场'],
    'D/ST 46+ Pts Allowed': ['团队防守 D/ST', '失分 46+', '每场'],
    'D/ST <100 Yds Allowed': ['团队防守 D/ST', '失码 <100', '每场'],
    'D/ST 100-199 Yds Allowed': ['团队防守 D/ST', '失码 100-199', '每场'],
    'D/ST 200-299 Yds Allowed': ['团队防守 D/ST', '失码 200-299', '每场'],
    'D/ST 300-349 Yds Allowed': ['团队防守 D/ST', '失码 300-349', '每场'],
    'D/ST 350-399 Yds Allowed': ['团队防守 D/ST', '失码 350-399', '每场'],
    'D/ST 400-449 Yds Allowed': ['团队防守 D/ST', '失码 400-449', '每场'],
    'D/ST 450-499 Yds Allowed': ['团队防守 D/ST', '失码 450-499', '每场'],
    'D/ST 500-549 Yds Allowed': ['团队防守 D/ST', '失码 500-549', '每场'],
    'D/ST 550+ Yds Allowed': ['团队防守 D/ST', '失码 550+', '每场'],
    'Rush Yds': ['冲球', '冲球码数', '每码'],
  };
  function groups(rules, query = '') {
    const out = new Map();
    for (const [key, value] of Object.entries(rules)) {
      const [group, label, unit] = Object.hasOwn(labels, key)
        ? labels[key]
        : ['其他', '未分类', '单位待核实'];
      if (![key, group, label].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
        continue;
      if (!out.has(group)) out.set(group, []);
      out.get(group).push({ key, label, unit, value });
    }
    return out;
  }
  const USERSCRIPT_VERSION = '0.6.5';
  const USERSCRIPT_PATH = 'userscripts/jffl-scoring.user.js';
  function mount(
    initialCurrent,
    initialSeason,
    initialBase = '../',
    load = root.JFFLScoringStore.get
  ) {
    if (!document.querySelector('#sr-view'))
      document.body.insertAdjacentHTML(
        'beforeend',
        `        <dialog id="sr-view" aria-labelledby="sr-title">
          <div class="sr-heading"><strong id="sr-title">计分规则</strong><button type="button" id="sr-close">关闭</button></div>
          <div class="sr-status-row">
            <p id="sr-source" role="status"></p>
            <button type="button" id="sr-seed-download" aria-label="下载计分种子" disabled>下载计分种子</button>
          </div>
          <details id="sr-seed-help">
            <summary>如何运行种子</summary>
            <ol class="sr-seed-steps">
              <li>先安装浏览器油猴扩展 Tampermonkey，再<a id="sr-userscript-link" href="./${USERSCRIPT_PATH}" rel="noopener">下载油猴脚本 V${USERSCRIPT_VERSION}</a>；点击 .user.js 链接后按提示确认安装。</li>
              <li>点击上方「下载计分种子」，保存 .seed.json 文件。</li>
              <li>打开 ESPN 目标联盟的计分设置并展开各组；在 JFFL 计分迁移面板选择「导入」，打开刚下载的种子文件。</li>
              <li>先备份并核对差异，再确认应用；脚本不会点击保存，需人工核对后点击 ESPN 保存。</li>
            </ol>
          </details>
          <p id="sr-seed-status" role="status" hidden></p>
          <div id="sr-seed-issues" hidden></div>
          <button type="button" id="sr-seed-retry" hidden>重试加载规则</button>
          <div class="sr-controls">
            <input type="search" aria-label="搜索计分规则" placeholder="搜索中文或英文项目" />
            <button type="button" id="sr-toggle">全部展开</button>
          </div>
          <div id="sr-list"></div>
        </dialog>`
      );
    const dialog = document.querySelector('#sr-view');
    if (!dialog) return;
    const open = document.querySelector('#sr-open');
    const source = dialog.querySelector('#sr-source');
    const list = dialog.querySelector('#sr-list');
    const search = dialog.querySelector('input');
    const toggle = dialog.querySelector('#sr-toggle');
    const seedBtn = dialog.querySelector('#sr-seed-download');
    const seedStatus = dialog.querySelector('#sr-seed-status');
    const seedIssues = dialog.querySelector('#sr-seed-issues');
    const seedRetry = dialog.querySelector('#sr-seed-retry');
    const userscriptLink = dialog.querySelector('#sr-userscript-link');
    if (dialog.dataset.mounted) {
      dialog._jfflRuleViewerContext?.(initialCurrent, initialSeason, initialBase);
      // 首页切换联盟会重建 #league-switch，旧按钮被替换；需把现有实例重新绑定到新按钮。
      const fresh = document.querySelector('#sr-open');
      if (fresh) {
        fresh.disabled = false;
        fresh.onclick = () => dialog._jfflRuleViewerOpen?.();
      }
      return;
    }
    dialog.dataset.mounted = 'true';
    let current = initialCurrent;
    let season = initialSeason;
    let base = initialBase;
    const seed = root.JFFLSeed;
    function updateUserscriptLink() {
      if (!userscriptLink) return;
      try {
        const url = new URL(base + USERSCRIPT_PATH, document.baseURI);
        if (typeof location === 'undefined' || url.origin === location.origin)
          userscriptLink.href = url.href;
      } catch (_err) {
        userscriptLink.href = USERSCRIPT_PATH;
      }
    }
    updateUserscriptLink();
    let rules = {},
      request,
      profile = null,
      seedToken = 0,
      mappingCache = null;
    function seedContext(info) {
      return {
        slug: info.slug,
        season,
        name: info.name || info.shortName || info.slug,
        leagueId: profile?.leagueId ?? info.leagueId,
      };
    }
    function updateSeedButton() {
      if (!seedBtn) return;
      const ctx = seedContext(current());
      const problem = seed?.sourceProblem(profile, ctx);
      seedBtn.disabled = !!problem;
      seedBtn.setAttribute('aria-label', '下载' + ctx.name + ' ' + season + ' 计分种子');
      seedRetry.hidden = !problem || !dialog.open;
      if (problem && !seedStatus.textContent.startsWith('已请求下载')) {
        seedStatus.hidden = false;
        seedStatus.textContent = problem + '，暂不可下载。';
      } else if (!problem && seedStatus.textContent.endsWith('，暂不可下载。')) {
        seedStatus.hidden = true;
        seedStatus.textContent = '';
      }
    }
    function loadMapping() {
      if (mappingCache) return mappingCache;
      const url = new URL(base + 'scoring/', document.baseURI);
      if (url.origin !== location.origin) return Promise.reject(Error('Invalid path'));
      mappingCache = Promise.all([
        fetch(new URL('seed-dictionary.json', url), { cache: 'no-cache' }).then((r) => {
          if (!r.ok) throw Error('结构字典加载失败');
          return r.json();
        }),
        fetch(new URL('seed-map.json', url), { cache: 'no-cache' }).then((r) => {
          if (!r.ok) throw Error('映射表加载失败');
          return r.json();
        }),
      ])
        .then(([dictionary, map]) => ({
          dictionaryVersion: map.dictionaryVersion,
          dictionary,
          candidateMap: map.candidateMap,
          statMapping: map.statMapping,
          optionsByKey: map.optionsByKey,
        }))
        .catch((err) => {
          mappingCache = null;
          throw err;
        });
      return mappingCache;
    }
    function showIssues(result, ctx, token) {
      seedIssues.replaceChildren();
      seedIssues.hidden = false;
      add(
        seedIssues,
        'strong',
        result.stats.unresolvedSourceItems +
          ' 个网站项目涉及 ' +
          result.issues.length +
          ' 行 ESPN 规则，源状态未确认，已排除：'
      );
      const ul = add(seedIssues, 'ul', '');
      for (const issue of result.issues) {
        const li = add(ul, 'li', '');
        add(
          li,
          'b',
          (issue.sourceKey || issue.key || '未知项') + (issue.key ? ' → ' + issue.key : '')
        );
        add(li, 'span', '原因：' + issue.reason + '；影响：' + issue.impact);
      }
      const confirm = add(
        seedIssues,
        'button',
        '仅下载已确认项（' + result.stats.outputRows + ' 行 · -partial）'
      );
      confirm.type = 'button';
      confirm.className = 'sr-seed-confirm';
      confirm.onclick = () => {
        if (token !== seedToken || !dialog.open || profile !== result.profile) return;
        try {
          seed.downloadSeed(result.seed, result.filename);
          seedStatus.hidden = false;
          seedStatus.textContent = seed.seedStatusMessage(ctx.name, ctx.season, result.stats);
        } catch (err) {
          seedStatus.hidden = false;
          seedStatus.textContent = '下载失败：' + err.message;
        }
      };
    }
    async function handleSeedDownload() {
      const ctx = seedContext(current());
      const locked = profile;
      const problem = seed?.sourceProblem(locked, ctx);
      if (!seed || problem) {
        seedStatus.hidden = false;
        seedStatus.textContent = problem || '计分规则尚未加载';
        return;
      }
      const token = ++seedToken;
      seedBtn.disabled = true;
      seedIssues.hidden = true;
      seedIssues.replaceChildren();
      seedStatus.hidden = false;
      seedStatus.textContent = '正在生成计分种子…';
      try {
        const mapping = await loadMapping();
        const stillValid = () =>
          token === seedToken &&
          dialog.open &&
          current().slug === ctx.slug &&
          season === ctx.season &&
          profile === locked &&
          seed.sourceProblem(locked, ctx) === null;
        if (!stillValid()) return;
        const result = seed.buildScoringSeed(ctx, locked, mapping);
        if (!stillValid()) return;
        result.profile = locked;
        if (result.issues.length) {
          seedStatus.textContent =
            '发现 ' + result.issues.length + ' 项待核对，请确认后再下载已确认项。';
          showIssues(result, ctx, token);
          return;
        }
        seed.downloadSeed(result.seed, result.filename);
        seedStatus.textContent = seed.seedStatusMessage(ctx.name, ctx.season, result.stats);
      } catch (err) {
        if (token !== seedToken) return;
        seedStatus.textContent = '生成种子失败：' + err.message;
      } finally {
        if (token === seedToken) updateSeedButton();
      }
    }
    function add(parent, tag, text) {
      const node = document.createElement(tag);
      node.textContent = text;
      parent.append(node);
      return node;
    }
    function render() {
      list.replaceChildren();
      toggle.textContent = '全部展开';
      for (const [name, rows] of groups(rules, search.value)) {
        const section = add(list, 'details', '');
        section.open = !!search.value || list.children.length === 1;
        add(section, 'summary', name + ' · ' + rows.length);
        for (const { key, label, unit, value } of rows) {
          const row = add(section, 'div', '');
          const title = add(row, 'span', label);
          add(title, 'small', key);
          add(row, 'small', unit);
          add(row, 'b', (value > 0 ? '+' : '') + value).className =
            value > 0 ? 'positive' : value < 0 ? 'negative' : 'zero';
        }
      }
      if (!list.children.length)
        add(list, 'p', Object.keys(rules).length ? '没有匹配的计分项' : '暂无可用规则');
    }
    search.oninput = render;
    toggle.onclick = () => {
      const expand = toggle.textContent === '全部展开';
      list.querySelectorAll('details').forEach((item) => (item.open = expand));
      toggle.textContent = expand ? '全部收起' : '全部展开';
    };
    dialog.querySelector('#sr-close').onclick = () => dialog.close();
    dialog.onclose = () => {
      request?.abort();
      seedToken++;
      profile = null;
      seedIssues.hidden = true;
      seedIssues.replaceChildren();
      seedStatus.hidden = true;
      seedStatus.textContent = '';
      seedRetry.hidden = true;
      updateSeedButton();
    };
    seedBtn.onclick = () => void handleSeedDownload();
    seedRetry.onclick = () => {
      seedStatus.hidden = true;
      seedStatus.textContent = '';
      void refresh(true);
    };
    dialog._jfflRuleViewerOpen = () => {
      search.value = '';
      seedStatus.hidden = true;
      seedStatus.textContent = '';
      seedIssues.hidden = true;
      seedIssues.replaceChildren();
      dialog.showModal();
      search.focus();
      void refresh();
    };
    open.disabled = false;
    open.onclick = () => dialog._jfflRuleViewerOpen();
    if (!dialog.dataset.refreshBound) {
      root.addEventListener('focus', () => {
        if (dialog.open) void dialog.refreshRules(true);
      });
      dialog.dataset.refreshBound = 'true';
    }
    dialog.refreshRules = refresh;
    dialog._jfflRuleViewerContext = (nextCurrent, nextSeason, nextBase) => {
      const changed = current().slug !== nextCurrent().slug || season !== nextSeason;
      current = nextCurrent;
      season = nextSeason;
      base = nextBase;
      updateUserscriptLink();
      if (changed && dialog.open) void refresh(true);
      else updateSeedButton();
    };
    updateSeedButton();
    async function refresh(force = false) {
      const info = current();
      dialog.querySelector('#sr-title').textContent =
        (info.shortName || info.name || info.slug) + ' · ' + season + ' 计分规则';
      const controller = new AbortController();
      request = controller;
      rules = {};
      profile = null;
      seedToken++;
      list.replaceChildren();
      seedIssues.hidden = true;
      seedIssues.replaceChildren();
      seedStatus.hidden = true;
      seedStatus.textContent = '';
      updateSeedButton();
      source.textContent = '正在读取本盟规则…';
      function show(selected) {
        if (
          !selected ||
          controller.signal.aborted ||
          controller !== request ||
          !dialog.open ||
          current().slug !== info.slug
        )
          return;
        const same =
          Object.keys(rules).length === Object.keys(selected.rules).length &&
          Object.entries(rules).every(([k, v]) => selected.rules[k] === v);
        rules = selected.rules;
        profile = selected;
        source.textContent = Object.keys(rules).length + ' 项 · ' + selected.source;
        updateSeedButton();
        if (!same || !list.children.length) render();
      }
      show(await load(info, season, base, { preview: show, force }));
    }
  }
  root.JFFLRuleViewer = { mount, groups };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLRuleViewer;
})(globalThis);
