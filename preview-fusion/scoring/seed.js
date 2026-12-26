(function (root) {
  'use strict';
  const FORMAT = 'JFFL-Seed';
  const VERSION = 1;
  const DICTIONARY_VERSION = '0.2.1';
  const SLOT_RB = '2';
  const SLOT_DST = '16';
  const SCOPES = new Set(
    'ALL OTHER QB RB WR TE K LB DB DL CB DT DE S D/ST FLEX UNSPECIFIED'.split(' ')
  );
  const UNVERIFIED = ['未核实', '未加载', '不匹配', '暂不可用', '索引快照'];

  function fail(message) {
    throw Error(message);
  }
  function finite(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }
  function truncate(text, max) {
    const str = String(text || '');
    return str.length <= max ? str : str.slice(0, max - 1) + '…';
  }
  function cloneCondition(condition) {
    return condition === null
      ? null
      : {
          metric: condition.metric,
          period: condition.period,
          min: condition.min,
          max: condition.max,
        };
  }
  function normalizeMapping(mapping) {
    const dict = mapping?.dictionary;
    const map = mapping?.candidateMap;
    const statMapping = mapping?.statMapping;
    if (mapping?.dictionaryVersion !== DICTIONARY_VERSION) fail('字典版本不支持');
    if (!Array.isArray(dict) || !dict.length || !map || typeof map !== 'object')
      fail('结构字典缺失');
    if (!statMapping || typeof statMapping !== 'object') fail('统计字段映射缺失');
    const optionsByKey = mapping.optionsByKey || {};
    if (typeof optionsByKey !== 'object' || Array.isArray(optionsByKey)) fail('计量选项校准表无效');
    const byKey = new Map();
    const byLegacy = new Map();
    const order = new Map();
    dict.forEach((entry, index) => {
      if (!entry || typeof entry.key !== 'string' || !SCOPES.has('ALL')) fail('字典项无效');
      byKey.set(entry.key, entry);
      order.set(entry.key, index);
      if (typeof entry.legacy === 'string' && entry.legacy) {
        if (!byLegacy.has(entry.legacy)) byLegacy.set(entry.legacy, []);
        byLegacy.get(entry.legacy).push(entry.key);
      }
    });
    for (const [key, options] of Object.entries(optionsByKey)) {
      if (!byKey.has(key) || !Array.isArray(options) || options.length !== 1 || options[0] !== '1')
        fail('计量选项校准项无效: ' + key);
    }
    return { dict, byKey, byLegacy, order, map, statMapping, optionsByKey };
  }
  function sourceProblem(profile, context) {
    if (!profile || !context) return '计分规则尚未加载';
    if (profile.slug !== context.slug || profile.season !== context.season)
      return '联盟或赛季上下文已变化';
    if (
      context.leagueId != null &&
      profile.leagueId != null &&
      String(profile.leagueId) !== String(context.leagueId)
    )
      return '联盟身份冲突';
    const src = String(profile.source || '');
    if (UNVERIFIED.some((word) => src.includes(word))) return '计分来源未核验';
    if (!profile.rules || !Object.keys(profile.rules).length) return '缺少本盟规则';
    const stats = profile.sourceStats;
    if (!Array.isArray(stats) || !stats.length)
      return '缺少结构化计分来源，需后端同步刷新 scoring.json';
    for (const item of stats) {
      if (!item || typeof item.statId !== 'string') return '结构化计分来源损坏';
      if (item.points != null && !finite(item.points)) return '结构化计分来源分值异常';
      const ov = item.pointsOverrides || {};
      if (typeof ov !== 'object' || Object.values(ov).some((v) => !finite(v)))
        return '结构化计分来源位置覆写异常';
    }
    return null;
  }
  function makeRow(entry, scope, points, optionsByKey) {
    const unit = entry.unit;
    const per = 1;
    const options = Object.hasOwn(optionsByKey, entry.key)
      ? [...optionsByKey[entry.key]]
      : unit === 'yard' || unit === 'catch'
        ? ['1']
        : [];
    return {
      key: entry.key,
      group: entry.group,
      code: entry.code,
      subject: entry.key.split('.')[0],
      scope,
      unit,
      per,
      condition: cloneCondition(entry.condition),
      options,
      points,
      // 零分规则统一按停用导出：避免「启用 · 0 分」在目标 ESPN 页面产生误启用。
      enabled: points !== 0,
    };
  }
  function buildScoringSeed(context, verifiedSource, mapping) {
    const m = normalizeMapping(mapping);
    if (!context || typeof context.slug !== 'string' || !context.slug) fail('缺少联盟标识');
    if (!Number.isSafeInteger(context.season)) fail('赛季无效');
    const problem = sourceProblem(verifiedSource, context);
    if (problem) fail(problem);
    const source = verifiedSource;
    const rules = source.rules;
    const stats = source.sourceStats;
    const byStat = new Map();
    for (const item of stats) {
      if (byStat.has(item.statId)) fail('结构化来源存在重复 statId: ' + item.statId);
      byStat.set(item.statId, item);
    }
    const rows = [];
    const seen = new Set();
    const modes = new Map();
    const issues = [];
    const audit = [];
    let zeroDisabled = 0;
    let unreadDisabled = 0;
    function mk(entry, scope, points) {
      return makeRow(entry, scope, points, m.optionsByKey);
    }

    function add(row, basis, sourceKey, statId, unread = false) {
      if (!m.byKey.has(row.key)) fail('未映射字典键: ' + row.key);
      const def = m.byKey.get(row.key);
      if (row.group !== def.group || row.code !== def.code || row.subject !== row.key.split('.')[0])
        fail('字典字段不一致: ' + row.key);
      if (!SCOPES.has(row.scope)) fail('位置不明: ' + row.key);
      if (typeof row.enabled !== 'boolean' || !finite(row.points))
        fail('状态或分值无效: ' + row.key);
      if (row.unit !== def.unit || !finite(row.per) || row.per <= 0) fail('计量异常: ' + row.key);
      if (!Array.isArray(row.options) || row.options.some((s) => typeof s !== 'string' || !s))
        fail('选项异常: ' + row.key);
      const nums = row.options.filter((s) => Number.isFinite(Number(s)));
      if (nums.length > 1 || (nums.length === 1 && Number(nums[0]) !== row.per))
        fail('计量冲突: ' + row.key);
      const c = def.condition;
      if (
        c === null
          ? row.condition !== null
          : !row.condition ||
            Object.keys(row.condition).length !== 4 ||
            Object.keys(c).some((k) => row.condition[k] !== c[k])
      )
        fail('触发条件与字典不符: ' + row.key);
      const id = row.key + '@' + row.scope;
      if (seen.has(id)) fail('重复 key/scope: ' + id);
      seen.add(id);
      rows.push(row);
      if (!row.enabled) {
        if (unread) unreadDisabled++;
        else zeroDisabled++;
      }
      audit.push({
        sourceKey,
        statId,
        basis: unread ? basis : row.points === 0 ? basis + ' · zero→disabled' : basis,
        key: row.key,
        scope: row.scope,
        points: row.points,
        enabled: row.enabled,
        options: [...row.options],
      });
    }
    function candidateKeys(english, statId) {
      if (statId === '24') return ['rush.ry'];
      const list = m.map[english];
      if (Array.isArray(list) && list.length) return list.map((c) => c.key);
      return m.byLegacy.get(english) || [];
    }
    function setMode(group, value) {
      if (modes.has(group) && modes.get(group) !== value) fail('位置模式冲突: ' + group);
      modes.set(group, value);
    }

    const rushItem = byStat.get('24');
    const rushOverrides = rushItem?.pointsOverrides || {};
    const otherRush = Object.entries(rushOverrides)
      .filter(([k, v]) => k !== SLOT_RB && finite(v))
      .map(([, v]) => v);
    const rushByPosition =
      finite(rushOverrides[SLOT_RB]) && otherRush.some((v) => v !== rushOverrides[SLOT_RB]);
    if (rushByPosition) setMode('Rushing', 'By Position');

    for (const [statId, english] of Object.entries(m.statMapping)) {
      const item = byStat.get(statId);
      const targetKeys = candidateKeys(english, statId);
      if (!targetKeys.length) {
        issues.push({
          sourceKey: english,
          statId,
          key: null,
          reason: '字典缺少该官网规则的显式映射',
          impact: '跳过，不猜测目标字段',
        });
        audit.push({
          sourceKey: english,
          statId,
          basis: 'UNMAPPED',
          skipReason: '字典缺少显式映射',
        });
        continue;
      }
      if (!item) {
        // 未读取项不单独阻断：统一在下方按「停用 0 分」补齐。
        continue;
      }
      const points = item.points;
      const ov = item.pointsOverrides || {};
      const dstOverride = ov[SLOT_DST];
      const first = m.byKey.get(targetKeys[0]);
      if (!first) {
        issues.push({
          sourceKey: english,
          statId,
          key: targetKeys[0],
          reason: '目标字典键不存在',
          impact: '跳过',
        });
        continue;
      }
      const group = first.group;
      // D/ST 区间项目：官网英文键直连字典，实际分值来自 D/ST 位置覆写
      if (english.startsWith('D/ST ') && targetKeys.length === 1 && finite(dstOverride)) {
        add(
          mk(first, 'UNSPECIFIED', dstOverride),
          'statId=' + statId + ' pointsOverrides[16]',
          english,
          statId
        );
        continue;
      }
      // 冲球位置分值：逐项按 ESPN 位置覆写区分 RB 与 OTHER
      if (group === 'Rushing') {
        for (const key of targetKeys) {
          const def = m.byKey.get(key);
          if (rushByPosition) {
            const ownRb = ov[SLOT_RB];
            const ownOthers = Object.entries(ov)
              .filter(([k, v]) => k !== SLOT_RB && finite(v))
              .map(([, v]) => v);
            const rbVal = finite(ownRb) ? ownRb : finite(points) ? points : rushOverrides[SLOT_RB];
            const otherVal = ownOthers.length
              ? ownOthers[0]
              : finite(points)
                ? points
                : otherRush[0];
            if (!finite(rbVal) || !finite(otherVal)) fail('冲球位置分值缺失: ' + statId);
            add(mk(def, 'RB', rbVal), 'statId=' + statId + ' pointsOverrides[2]', english, statId);
            add(
              mk(def, 'OTHER', otherVal),
              'statId=' + statId + ' pointsOverrides[other]',
              english,
              statId
            );
          } else {
            if (!finite(points)) fail('冲球分值缺失: ' + statId);
            add(mk(def, 'ALL', points), 'statId=' + statId + ' points', english, statId);
            setMode('Rushing', 'Same for All Positions');
          }
        }
        continue;
      }
      // 传球 / 接球：无位置覆写，全位置统一
      if (group === 'Passing' || group === 'Receiving') {
        if (!finite(points)) fail('分值缺失: ' + statId);
        for (const key of targetKeys) {
          add(mk(m.byKey.get(key), 'ALL', points), 'statId=' + statId + ' points', english, statId);
          setMode(group, 'Same for All Positions');
        }
        continue;
      }
      // 球员行与 D/ST 行分列：player=points，dst=pointsOverrides[16]。
      // 即使两者分值相同（如 INT/KR/PR/FR/BLKK Return TD 均为 6 分），
      // 只要字典存在对应 dst.* 键且源提供 D/ST 位置覆写，就必须同时输出两行，
      // 不能让 dst.* 落入下方「未读取补 0」而被误停用。
      if (finite(dstOverride)) {
        const dstKey = 'dst.' + targetKeys[0].split('.').slice(1).join('.');
        if (dstKey !== targetKeys[0] && m.byKey.has(dstKey)) {
          if (!finite(points)) fail('球员分值缺失: ' + statId);
          add(mk(first, 'UNSPECIFIED', points), 'statId=' + statId + ' points', english, statId);
          add(
            mk(m.byKey.get(dstKey), 'UNSPECIFIED', dstOverride),
            'statId=' + statId + ' pointsOverrides[16]',
            english,
            statId
          );
          continue;
        }
      }
      const value = english.startsWith('D/ST ') && finite(dstOverride) ? dstOverride : points;
      if (!finite(value)) fail('分值缺失: ' + statId);
      for (const key of targetKeys) {
        add(
          mk(m.byKey.get(key), 'UNSPECIFIED', value),
          'statId=' +
            statId +
            (english.startsWith('D/ST ') && finite(dstOverride)
              ? ' pointsOverrides[16]'
              : ' points'),
          english,
          statId
        );
      }
    }

    // 未读取项统一补齐为「停用 · 0 分」：字典全量 148 键中网站 69 项未覆盖的部分，
    // 按所在组的位置模式展开（Same for All Positions → ALL；By Position → RB/OTHER；
    // 其余 D/ST、Kicking、Misc、IDP、Team、Punting → UNSPECIFIED）。
    const confirmedRows = rows.length;
    function fillScopes(group) {
      const mode = modes.get(group) || '';
      if (/same for all positions/i.test(mode)) return ['ALL'];
      const scopes = new Set();
      for (const row of rows) if (row.group === group) scopes.add(row.scope);
      const nonWhole = [...scopes].filter((s) => s !== 'ALL' && s !== 'UNSPECIFIED');
      if (/by position/i.test(mode)) return nonWhole.length ? nonWhole : ['RB', 'OTHER'];
      return scopes.size ? [...scopes] : ['UNSPECIFIED'];
    }
    const coveredKeys = new Set(rows.map((r) => r.key));
    for (const def of m.dict) {
      if (coveredKeys.has(def.key)) continue;
      for (const scope of fillScopes(def.group)) {
        add(makeRow(def, scope, 0, m.optionsByKey), 'unread→disabled 0', '未读取', null, true);
      }
    }

    // 按字典顺序稳定输出
    rows.sort(
      (a, b) =>
        (m.order.get(a.key) ?? 9999) - (m.order.get(b.key) ?? 9999) ||
        a.scope.localeCompare(b.scope)
    );
    if (rows.length === 0) fail('没有可导出的已确认规则');

    // 复刻 V0.6-C createImporter.validate 的位置冲突守卫
    const modeByGroup = new Map(modes);
    const scopesByKey = new Map();
    for (const row of rows) {
      const set = scopesByKey.get(row.key) || new Set();
      set.add(row.scope);
      scopesByKey.set(row.key, set);
      if (set.size > 1 && (set.has('ALL') || set.has('UNSPECIFIED')))
        fail(row.key + ' 的位置与分组模式冲突');
      if (/same for all positions/i.test(modeByGroup.get(row.group) || '') && row.scope !== 'ALL')
        fail(row.key + ' 的位置与分组模式冲突');
    }
    const modesList = [...modes.entries()]
      .sort((a, b) => {
        const ga = m.dict.findIndex((d) => d.group === a[0]);
        const gb = m.dict.findIndex((d) => d.group === b[0]);
        return ga - gb;
      })
      .map(([group, value]) => ({ group, value }));

    const leagueName = context.name || context.shortName || context.slug;
    const unresolvedKeys = new Set(issues.map((i) => i.key).filter(Boolean));
    const unresolvedSourceItems = new Set(issues.map((i) => i.sourceKey).filter(Boolean));
    const description = truncate(
      'JFFL 网站 ' +
        Object.keys(rules).length +
        ' 项已核验规则；种子 ' +
        rows.length +
        ' 行（启用 ' +
        rows.filter((r) => r.enabled).length +
        ' / 停用 ' +
        (rows.length - rows.filter((r) => r.enabled).length) +
        '，其中未读取补 0 ' +
        unreadDisabled +
        ' 行）；待核对 ' +
        unresolvedKeys.size +
        ' 项；导入前请备份。',
      180
    );
    const seed = {
      format: FORMAT,
      version: VERSION,
      dictionaryVersion: DICTIONARY_VERSION,
      source: 'ESPN',
      sport: 'NFL',
      coverage: 'partial',
      hidden: 0,
      folds: 0,
      modes: modesList,
      rules: rows,
      meta: {
        name: truncate(leagueName + ' · ' + context.season + ' 计分规则', 60),
        description,
      },
    };
    return {
      seed,
      issues,
      audit,
      stats: {
        sourceRules: Object.keys(rules).length,
        outputRows: rows.length,
        unresolved: unresolvedKeys.size,
        unresolvedSourceItems: unresolvedSourceItems.size,
        zeroDisabled,
        unreadDisabled,
        enabledRows: rows.filter((r) => r.enabled).length,
        confirmed: confirmedRows,
      },
      filename:
        'JFFL-' +
        context.slug +
        '-' +
        context.season +
        (issues.length ? '-partial' : '') +
        '.seed.json',
    };
  }
  function seedStatusMessage(leagueName, season, stats) {
    return (
      '已请求下载 · ' +
      leagueName +
      ' ' +
      season +
      ' · 网站 ' +
      stats.sourceRules +
      ' 项 → 种子 ' +
      stats.outputRows +
      ' 行 · 待核对 ' +
      stats.unresolved +
      ' 项'
    );
  }
  function downloadSeed(seed, filename, deps = {}) {
    const w = deps.win || root;
    const doc = deps.document || w.document;
    const makeUrl = deps.createObjectURL || ((blob) => URL.createObjectURL(blob));
    const revoke = deps.revokeObjectURL || ((url) => URL.revokeObjectURL(url));
    const delay = deps.delayMs ?? 1000;
    if (!doc || typeof doc.createElement !== 'function') fail('浏览器环境不可用');
    const json = JSON.stringify(seed, null, 2) + '\n';
    const blob = new Blob([json], { type: 'application/json;charset=utf-8' });
    if (blob.size > 1500000) fail('种子文件超过 1.5 MB');
    const url = makeUrl(blob);
    const anchor = doc.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.rel = 'noopener';
    anchor.hidden = true;
    doc.body.appendChild(anchor);
    anchor.click();
    setTimeout(() => {
      revoke(url);
      anchor.remove?.();
    }, delay);
    return { filename, bytes: blob.size };
  }
  root.JFFLSeed = {
    FORMAT,
    VERSION,
    DICTIONARY_VERSION,
    buildScoringSeed,
    downloadSeed,
    sourceProblem,
    seedStatusMessage,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLSeed;
})(globalThis);
