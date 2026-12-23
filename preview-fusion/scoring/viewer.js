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
  function valid(rules) {
    return (
      rules &&
      typeof rules === 'object' &&
      !Array.isArray(rules) &&
      Object.keys(rules).length > 0 &&
      Object.values(rules).every(Number.isFinite)
    );
  }
  function select(info, season, doc) {
    if (doc && doc.leagueSlug === info.slug && doc.season === season && valid(doc.rules)) {
      const different =
        !valid(info.rules) ||
        Object.keys(info.rules).length !== Object.keys(doc.rules).length ||
        Object.entries(doc.rules).some(([k, v]) => info.rules[k] !== v);
      return {
        rules: doc.rules,
        source:
          '联盟配置 · scoring.json' +
          (different && info.rules ? ' ｜与图鉴计分配置不一致，本页不改变图鉴得分。' : ''),
      };
    }
    return {
      rules: valid(info.rules) ? info.rules : {},
      source:
        info.source === 'default_jffl'
          ? '图鉴默认规则，未核实为联盟完整配置'
          : '图鉴索引快照，未加载独立联盟配置',
    };
  }
  function resolve(info, season, entry, doc, archive) {
    const matches = (d) =>
      d &&
      d.leagueSlug === info.slug &&
      d.season === season &&
      entry?.slug === info.slug &&
      entry.season === season &&
      entry.leagueId != null &&
      String(d.leagueId) === String(entry.leagueId) &&
      valid(d.rules);
    if (matches(doc)) return select(info, season, doc);
    if (matches(archive)) {
      const result = select(info, season, archive);
      result.source = result.source.replace('联盟配置 · scoring.json', '仓库归档 · 非实时');
      return result;
    }
    if (!info.rules) return { rules: {}, source: '未获取到本联盟规则' };
    return select(info, season, null);
  }
  async function read(path, signal, base) {
    const url = new URL(base + path, document.baseURI);
    if (url.origin !== location.origin || !url.pathname.endsWith('.json'))
      throw Error('Invalid path');
    const response = await fetch(url, { signal, cache: 'no-cache' });
    if (!response.ok) throw Error('Unavailable');
    return response.json();
  }
  function mount(current, season, base = '../') {
    if (!document.querySelector('#sr-view'))
      document.body.insertAdjacentHTML(
        'beforeend',
        `        <dialog id="sr-view" aria-labelledby="sr-title">
          <div class="sr-heading"><strong id="sr-title">计分规则</strong><button type="button" id="sr-close">关闭</button></div>
          <p id="sr-source" role="status"></p>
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
    let rules = {},
      request;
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
    dialog.onclose = () => request?.abort();
    open.disabled = false;
    open.onclick = async () => {
      const info = current();
      dialog.querySelector('#sr-title').textContent =
        (info.shortName || info.name || info.slug) + ' · ' + season + ' 计分规则';
      search.value = '';
      dialog.showModal();
      search.focus();
      const controller = new AbortController();
      request = controller;
      const show = (entry, doc) => {
        const selected = resolve(info, season, entry, doc, root.JFFLRuleArchive?.[info.slug]);
        rules = selected.rules;
        source.textContent = Object.keys(rules).length + ' 项 · ' + selected.source;
        render();
      };
      rules = {};
      list.replaceChildren();
      source.textContent = '正在读取本盟规则…';
      let entry = info.leagueId ? info : null;
      let doc;
      const timer = setTimeout(() => controller.abort(), 5000);
      try {
        if (!entry) {
          const manifest = await read('data/leagues.json', controller.signal, base);
          entry = manifest.leagues.find((l) => l.slug === info.slug && l.season === season);
        }
        const path = entry?.scoring || (entry?.dataDir && entry.dataDir + '/scoring.json');
        if (path) doc = await read(path, controller.signal, base);
      } catch {
        // Use the matching read-only snapshot on transport failure.
      } finally {
        clearTimeout(timer);
        if (dialog.open && controller === request) show(entry, doc);
      }
    };
  }
  root.JFFLRuleViewer = { mount, groups, select, resolve };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLRuleViewer;
})(globalThis);
