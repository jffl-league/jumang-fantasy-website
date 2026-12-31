/* Pure HTML markup builders for JFFL Player Data Center list rows and source panels. */
(function (root) {
  'use strict';

  const u = root.JFFLUtils || {};
  const esc =
    u.esc ||
    ((v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
      ));
  const fixed =
    u.fixed || ((n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'));
  const modelMod =
    root.JFFLAtlasCenterListModel ||
    (typeof require === 'function' ? require('./center-list-model.js') : null);
  const baseMod =
    root.JFFLAtlasCenterBase ||
    (typeof require === 'function' ? require('./center-base.js') : null);
  const { BASE_COLUMNS, entityStatus, entityStateLabel, resolveOfficialAtlasId, weeksLabel } =
    modelMod;

  function baseHeadMarkup() {
    return BASE_COLUMNS.map((col) => {
      const hintAttr = col.hint ? ` title="${esc(col.hint)}"` : '';
      if (col.sortable === false) {
        return `<th scope="col" class="${col.className}" id="center-th-${col.key}"${hintAttr}>${esc(col.label)}</th>`;
      }
      return (
        `<th scope="col" class="${col.className}" id="center-th-${col.key}" aria-sort="none"${hintAttr}>` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${col.key}" aria-label="按${esc(col.label)}排序">` +
        `<span class="sort-full">${esc(col.label)}</span><span class="sort-short" aria-hidden="true">${esc(col.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${col.key}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }).join('');
  }

  function compareCheckboxMarkup(key, name, pos, opts = {}) {
    if (!opts.compareOpen) return '';
    const label = String(name || '该球员').replace(/[<>"&]/g, '');
    return `<input type="checkbox" class="center-row-check" data-center-action="compare-check" data-base-key="${esc(key)}" data-name="${esc(name || '')}" data-pos="${esc(pos || '')}" aria-label="将${esc(label)}加入对比" title="将 ${esc(label)} 加入对比" ${opts.compared ? 'checked' : ''} />`;
  }

  function dstBadge(team) {
    const raw = String(team || '')
      .trim()
      .toUpperCase();
    const code = raw === 'LA' ? 'LAR' : raw === 'WAS' ? 'WSH' : raw;
    const fallback = '<b class="dst-code">' + esc(code || 'DST') + '</b>';
    if (!/^[A-Z]{2,3}$/.test(code)) return fallback;
    return `<span class="dst-emblem" aria-hidden="true"><img loading="lazy" decoding="async" alt="" src="https://a.espncdn.com/i/teamlogos/nfl/500/${code.toLowerCase()}.png">${fallback}</span>`;
  }

  // 手机端 DST 名称：桌面端保留完整 "队名 D/ST"，窄屏通过 .dst-suffix 隐藏后缀并由位置徽标表达。
  function dstNameMarkup(name) {
    const full = String(name ?? '');
    const match = full.match(/^(.*?)(\s+D\/ST)$/i);
    if (!match) return esc(full);
    return `${esc(match[1])}<span class="dst-suffix">${esc(match[2])}</span>`;
  }

  function renderBaseRowMarkup(row, opts = {}) {
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const isAtlas = row.status === 'atlas' && row.hasAtlas;
    const rank = opts.sharedDraft
      ? String(row.displayRank ?? '—')
      : isAtlas && row.atlasRank != null
        ? String(row.atlasRank)
        : '—';
    const fullNameTitle = opts.viewMode ? ` title="${esc(row.name || '（未知球员）')}"` : '';
    let nameCell = `<button type="button" class="center-player-button${row.status === 'team_entity' ? ' dst-name-button' : ''}"${row.status === 'team_entity' ? ` aria-label="${esc(row.name || '（未知球员）')}"` : ''} data-center-action="base-detail" data-center-player-id="${esc(row.playerKey)}" title="${opts.viewMode ? esc(row.name || '（未知球员）') : '查看基础摘要（暂无球员图鉴）'}">${row.status === 'team_entity' ? dstNameMarkup(row.name || '（未知球员）') : esc(row.name || '（未知球员）')}</button>`;
    if (isAtlas) {
      const atlasId = row.atlasId || resolveOfficialAtlasId(row.playerKey, opts.identityIndex);
      const league = encodeURIComponent(String(opts.league || ''));
      const href = `./?league=${league}&player=${encodeURIComponent(atlasId)}`;
      nameCell = `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.playerKey)}"${fullNameTitle}${opts.showTotal && Number.isFinite(row.total) ? ` data-season-total="${esc(fixed(row.total))} 分"` : ''}>${esc(row.name || '（未知球员）')}</a>`;
    }
    const teamTag =
      row.status === 'team_entity'
        ? '<span class="center-status-tag center-team-tag" data-center-row-state="球队防守组">D/ST 团队</span>'
        : '';
    const entityFlag = row.status === 'team_entity' ? ' data-center-entity="team_entity"' : '';
    const posTitle = row.positionMissing ? ` title="${esc(row.positionNote || '位置缺失')}"` : '';
    const fixedPart =
      `<tr class="center-row center-row-base center-row-${esc(row.status)}${highlighted}" data-center-row-id="${esc(row.playerKey)}" data-center-row-status="${esc(row.status)}"${entityFlag}>` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.playerKey, row.name, row.pos, opts)}${row.status === 'team_entity' ? dstBadge(row.team) : '<span class="avatar avatar-empty" aria-hidden="true"></span>'}${nameCell}${teamTag}</div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge${row.positionMissing ? ' is-missing' : ''}"${posTitle}>${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
      `<td class="c-team">${esc(row.teamLabel || row.team || '—')}</td>` +
      `<td class="c-status"><span class="center-status-tag" data-center-row-state="${esc(row.statusLabel)}">${esc(row.statusLabel)}</span></td>` +
      `<td class="c-note">${esc(row.note || '—')}</td>` +
      '</tr>'
    );
  }

  function sourceLineMarkup(info) {
    return (
      `<li data-source-id="${esc(info.id)}">` +
      `<b>${esc(info.label)}</b>` +
      `<span>来源类型：${esc(info.typeLabel)}</span>` +
      `<span>适用联盟：${esc(info.appliesTo)}</span>` +
      `<span>赛季：${esc(info.season)}</span>` +
      `<span>覆盖：${esc(info.coverage)}</span>` +
      `<span>观测时间：${esc(info.observedAt)}</span>` +
      (info.note ? `<em>${esc(info.note)}</em>` : '') +
      '</li>'
    );
  }

  function renderAtlasSourcesMarkup(model) {
    const entries = Object.values(model?.index?.scoringByLeague || {});
    const leagueNames = entries
      .map((entry) => entry?.shortName || entry?.name || entry?.slug)
      .filter(Boolean);
    const coverage = `覆盖 ${weeksLabel(model?.weeksReg)}`;
    const info = {
      id: 'atlas_index',
      label: '球员图鉴索引（atlas-index.json）',
      typeLabel: '图鉴索引',
      appliesTo: leagueNames.join(' / ') || '—',
      season: String(model?.season ?? '—'),
      coverage,
      observedAt: '时间未提供',
      note: '图鉴球员按当前联盟赛季得分排名。仅有基础资料的球员保留在列表中，D/ST 在独立位置内排名。',
    };
    const marketNote = baseMod
      ? baseMod.MARKET_ARCHIVE_NOTE
      : 'W13 市场归档不进入当前图鉴计分，也不得标注为今日更新。';
    return (
      `<ul class="center-source-list">${sourceLineMarkup(info)}</ul>` +
      `<p class="center-source-note" data-source="market">${esc(marketNote)}</p>`
    );
  }

  function renderBaseSourcesMarkup(baseModel) {
    if (!baseModel) {
      return `<p class="center-source-note" data-source="status">${esc('基础名单数据尚未就绪，获取成功后在此显示来源、覆盖时间与资料状态。')}</p>`;
    }
    const meta = baseModel.meta || {};
    const sources = Array.isArray(meta.sources) ? meta.sources : [];
    const items = sources
      .map((source) => (baseMod && baseMod.formatSource ? baseMod.formatSource(source) : null))
      .filter(Boolean)
      .map(sourceLineMarkup)
      .join('');
    const counts = meta.counts || {};
    const exclusions = meta.exclusions || {};
    const parts = [
      `<ul class="center-source-list">${items || '<li><b>来源未提供</b><span>观测时间：时间未提供</span></li>'}</ul>`,
    ];
    const statusLine =
      `资料状态：图鉴可用 ${counts.atlas ?? '—'} · 仅基础资料 ${counts.baseOnly ?? '—'} · D/ST 团队 ${counts.dst ?? '—'} · 总计 ${counts.all ?? baseModel.rows.length}` +
      (meta.dataVersion ? ` · 数据版本 ${meta.dataVersion}` : '');
    parts.push(`<p class="center-source-note" data-source="status">${esc(statusLine)}</p>`);
    if (counts.missingPosition != null) {
      const extras = [
        `缺位置 ${counts.missingPosition}`,
        counts.freeAgentTeam != null ? `自由球员（FA） ${counts.freeAgentTeam}` : null,
        counts.missingTeam != null ? `球队未提供 ${counts.missingTeam}` : null,
      ]
        .filter(Boolean)
        .join(' · ');
      if (extras) {
        parts.push(
          `<p class="center-source-note" data-source="quality">${esc(`缺项：${extras}`)}</p>`
        );
      }
    }
    if (exclusions.marketArchive) {
      parts.push(
        `<p class="center-source-note" data-source="market">${esc(exclusions.marketArchive)}</p>`
      );
    }
    if (exclusions.parquetOnlyNotListed != null) {
      parts.push(
        `<p class="center-source-note" data-source="excluded">${esc(`未并入：${exclusions.parquetOnlyNotListed} 条历史名录未被图鉴或当前名册快照观测，不把历史数据当作实时榜。`)}</p>`
      );
    }
    parts.push(
      `<p class="center-source-note" data-source="privacy">${esc('已脱敏：不展示经理、范特西所属队、阵容槽位、IR 归属、预计得分与原始归档。')}</p>`
    );
    return parts.join('');
  }

  function renderNonAtlasRowMarkup(row, opts = {}, status) {
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const tag = status === 'team_entity' ? '球队防守组' : '暂无完整图鉴';
    const stateLabel = entityStateLabel(row);
    const avatar = row.headshot ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">` : '';
    const fixedPart =
      `<tr class="center-row center-row-${esc(status)}${highlighted}" data-center-row-id="${esc(row.id)}" data-center-row-status="${esc(status)}">` +
      `<td class="c-rank">—</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.id, row.name, row.pos, opts)}<span class="avatar${avatar ? '' : ' avatar-empty'}" aria-hidden="true">${avatar}</span>` +
      `<span class="center-player-static" aria-disabled="true" title="${esc(stateLabel)}">${esc(row.name || '（未知球员）')}</span>` +
      `<span class="center-status-tag" data-center-row-state="${esc(stateLabel)}">${esc(tag)}</span></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
      `<td class="c-team">${esc(row.team || '—')}</td>` +
      `<td class="c-total">—</td>` +
      `<td class="c-ppg">—</td>` +
      `<td class="c-posrank">—</td>` +
      `<td class="c-bye">${esc(row.bye == null ? '—' : String(row.bye))}</td>` +
      '</tr>'
    );
  }

  function renderRowMarkup(row, opts = {}) {
    const status = entityStatus(row);
    if (status !== 'atlas') return renderNonAtlasRowMarkup(row, opts, status);
    const atlasId = resolveOfficialAtlasId(row.id, opts.identityIndex);
    const league = encodeURIComponent(String(opts.league || ''));
    const href = `./?league=${league}&player=${encodeURIComponent(atlasId)}`;
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const unranked = row.valid ? '' : ' is-unranked';
    const avatar = row.headshot ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">` : '';
    const rank = row.rank == null ? '—' : String(row.rank);
    const posRank = row.posRank == null ? '—' : String(row.posRank);
    const fullNameTitle = opts.viewMode ? ` title="${esc(row.name || '（未知球员）')}"` : '';
    const fixedPart =
      `<tr class="center-row${highlighted}${unranked}" data-center-row-id="${esc(row.id)}" data-player-role="${esc(row.pos)}">` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.id, row.name, row.pos, opts)}<a class="avatar center-photo-link${avatar ? '' : ' avatar-empty'}" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.id)}" aria-label="查看${esc(row.name)}的球员图鉴">${avatar}</a>` +
      `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.id)}"${fullNameTitle}${opts.showTotal && Number.isFinite(row.total) ? ` data-season-total="${esc(fixed(row.total))} 分"` : ''}>${esc(row.name || '（未知球员）')}</a></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
      `<td class="c-team">${esc(row.team || '—')}</td>` +
      `<td class="c-total">${esc(fixed(row.total))}</td>` +
      `<td class="c-ppg">${esc(fixed(row.ppg))}</td>` +
      `<td class="c-posrank">${esc(posRank)}</td>` +
      `<td class="c-bye">${esc(row.bye == null ? '—' : String(row.bye))}</td>` +
      '</tr>'
    );
  }

  const api = {
    baseHeadMarkup,
    compareCheckboxMarkup,
    dstBadge,
    dstNameMarkup,
    renderBaseRowMarkup,
    sourceLineMarkup,
    renderAtlasSourcesMarkup,
    renderBaseSourcesMarkup,
    renderNonAtlasRowMarkup,
    renderRowMarkup,
  };
  root.JFFLAtlasCenterListRender = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
