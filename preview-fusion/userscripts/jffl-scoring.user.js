// ==UserScript==
// @name         JFFL · ESPN 计分种子与批量编辑
// @namespace    https://jumangfantasyfootball.cn/
// @version      0.6.5
// @description  识别 ESPN Fantasy Football 计分编辑页，手动读取当前页面的候选规则。确认后逐项切换开关或填写分数，不点击保存。
// @match        https://fantasy.espn.com/football/*
// @match        https://fantasy.espn.com/games/ffl/*
// @run-at       document-idle
// @noframes
// @grant        GM_registerMenuCommand
// ==/UserScript==
(() => {
  'use strict';
  const id = 'jffl-scoring-inspector-v01';
  if (document.getElementById(id)) return;
  const all = (root, selector) => Array.from(root.querySelectorAll(selector));
  const tidy = v => String(v == null ? '' : v).replace(/\s+/g,' ').trim();
  const text = e => e ? tidy(e.innerText || e.textContent) : '';
  const visible = e => !!e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const headings = 'h1,h2,h3,h4,h5,h6,legend,caption,[role=heading],.Table__Title,.Card__Header__Title,[class*="sectionTitle"]';
  const rowSel = 'tr,[role=row],[data-stat-id],[data-statid],[data-scoring-item],.form-group,.Form__Group,.scoring-row,li';
  const controls = 'input:not([type]),input[type=text],input[type=number],input[type=checkbox],input[type=radio],input[type=range],select,[role=switch],[role=checkbox],[role=radio],[role=spinbutton],[role=slider],[role=combobox],[aria-haspopup=listbox],[contenteditable=true]';
  const exclude = 'header nav,nav,footer,aside,[role=search],[role=navigation],[role=searchbox],input[type=password],input[type=hidden],input[type=email],input[type=search]';
  const category = /^(passing|rushing|receiving|kicking|returning|team defense|defen[cs]e|defensive|individual defensive|miscellaneous|special teams|other|offense|idp|d\/st|punting|传球|冲球|接球|踢球|防守|特殊组)/i;
  const scoreTitle = /^(?:edit |custom |league |fantasy )*(?:scoring(?: settings| rules| categories| system)?|计分规则|计分设置|积分设置)$/i;
  const num = /^[+\-−]?(?:\d+(?:\.\d*)?|\.\d+)$/;
  const settingsPage=()=>/^\/football\/league\/settings\/?$/i.test(location.pathname);
  function locate() {
    if (settingsPage()) {
      const bodyText=document.body.innerText;
      const scoreMarkers=/categories selected|same for all positions|submit scoring settings|passing yards|rushing yards/i;
      if(scoreMarkers.test(bodyText)) return document.body;
      return null;
    }
    const path = location.protocol === 'https:' ? location.pathname + location.hash : '';
    const dedicated = /scoring|score-settings/i.test(path);
    const main = document.querySelector('main,[role=main]') || document.body;
    const hs = all(main,headings).filter(visible);
    const title = hs.find(h => scoreTitle.test(text(h)));
    const submit = all(main,'button,input[type=submit]').find(b => /submit scoring settings/i.test(text(b) || b.value));
    const groups = hs.filter(h => category.test(text(h)));
    const settings = /settings|lmtools|leaguemanager/i.test(path);
    if (!dedicated && !submit && !(title && (settings || groups.length || /^edit scoring/i.test(text(title)))) && !(settings && groups.length >= 2)) return null;
    let area = submit?.closest('form') || main;
    // Mixed settings pages: do not read sibling forms.
    if (!dedicated && !submit && title) {
      const section = title.closest('section,fieldset,form,.Card,[role=region]');
      if (section) area = section;
      else if (!groups.length && !/^edit scoring/i.test(text(title))) return null;
    }
    return area;
  }
  function rowFor(el, area) {
    // Find the smallest common parent of the checkbox and score, even on div-based layouts.
    const box='input[type=checkbox],[role=checkbox],[role=switch]';
    const field='input[type=number],input[type=text],input:not([type]),[role=spinbutton]';
    let container=el.parentElement;
    for(let depth=0;container && container!==area && depth<8;depth++,container=container.parentElement){
      if(container.matches('table,tbody,form,main,fieldset'))break;
      const check=container.querySelectorAll(box);
      if(check.length>1)break;
      if(check.length===1 && container.querySelector(field) && plain(container))return container;
    }
    const explicit = el.closest(rowSel);
    if (explicit && area.contains(explicit)) return explicit;
    let p = el.parentElement;
    for (let i=0; p && p!==area && i<5; i++,p=p.parentElement) {
      if (p.matches('form,table,tbody,fieldset,section') || p.querySelector(headings)) break;
      if (p.querySelectorAll(controls).length > 8) break;
      if (plain(p) && !/^(points?|pts?|value|enabled?|分值)$/i.test(plain(p))) return p;
    }
    return el;
  }
  function plain(el) {
    if (!el || el.matches(controls)) return '';
    const walk = document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
    const parts=[];
    while (walk.nextNode()) {
      const p=walk.currentNode.parentElement;
      if (!p.closest(controls+',script,style,svg,button,[hidden]')) parts.push(walk.currentNode.nodeValue);
    }
    return tidy(parts.join(' ')).slice(0,150);
  }
  function label(el) {
    return tidy(el.getAttribute('aria-label')) ||
      tidy((el.getAttribute('aria-labelledby') || '').split(/\s+/).map(k=>text(document.getElementById(k))).join(' ')) ||
      Array.from(el.labels || []).map(plain).filter(Boolean).join(' ') || tidy(el.title);
  }
  const catalog={
  "Pass Yds": "3",
  "Pass TD": "4",
  "Pass 400+ Bonus": "18",
  "Pass 2PT": "19",
  "Pass INT": "20",
  "QB Sacked": "64",
  "Rush Yds (RB)": "24",
  "Rush Yds (Other)": "24",
  "Rush TD": "25",
  "Rush 2PT": "26",
  "Rec Yds": "42",
  "Rec TD": "43",
  "Rec 2PT": "44",
  "Reception (PPR)": "53",
  "Rec 200+ Bonus": "57",
  "Fumble Rec TD": "63",
  "Fumble": "68",
  "Fumble Lost": "72",
  "PAT Made": "86",
  "PAT Missed": "88",
  "FG Missed": "85",
  "FG Made (0-39 yds)": "80",
  "FG Made (40-49 yds)": "77",
  "FG Made (50-59 yds)": "198",
  "FG Made (60+ yds)": "201",
  "Solo Tackles": "108",
  "Assisted Tackles": "107",
  "Total Tackles": "109",
  "Sacks": "99",
  "Passes Defended": "113",
  "Def INT": "95",
  "Forced Fumble": "106",
  "Fumble Rec": "96",
  "Safety": "98",
  "Blocked Kick": "97",
  "INT Return TD": "103",
  "Fumble Return TD": "104",
  "Def 2PT Return": "206",
  "Def 1PT Safety": "209",
  "D/ST Sacks": "99",
  "D/ST Def INT": "95",
  "D/ST Forced Fumble": "106",
  "D/ST Fumble Rec": "96",
  "D/ST Safety": "98",
  "D/ST Blocked Kick": "97",
  "Blocked Kick Return TD": "93",
  "KR TD": "101",
  "PR TD": "102",
  "Kickoff Return Yds": "114",
  "Punt Return Yds": "115",
  "D/ST Def 2PT Return": "206",
  "D/ST Def 1PT Safety": "209",
  "D/ST 0 Pts Allowed": "89",
  "D/ST 1-6 Pts Allowed": "90",
  "D/ST 7-13 Pts Allowed": "91",
  "D/ST 14-17 Pts Allowed": "92",
  "D/ST 18-27 Pts Allowed": "122",
  "D/ST 28-34 Pts Allowed": "123",
  "D/ST 35-45 Pts Allowed": "124",
  "D/ST 46+ Pts Allowed": "125",
  "D/ST <100 Yds Allowed": "128",
  "D/ST 100-199 Yds Allowed": "129",
  "D/ST 200-299 Yds Allowed": "130",
  "D/ST 300-349 Yds Allowed": "131",
  "D/ST 350-399 Yds Allowed": "132",
  "D/ST 400-449 Yds Allowed": "133",
  "D/ST 450-499 Yds Allowed": "134",
  "D/ST 500-549 Yds Allowed": "135",
  "D/ST 550+ Yds Allowed": "136",
  "Rush Yds": "24",
  "pass_attempt": null,
  "pass_completion": null,
  "pass_incomplete": null,
  "pass_td_40": null,
  "pass_td_50": null,
  "rush_attempt": null,
  "rush_td_40": null,
  "rush_td_50": null,
  "rush_first_down": null
};
  const dictionary=[
    {"group":"Passing","code":"PY","key":"pass.py","label":"PY Every passing yards","legacy":"Pass Yds","unit":"yard","condition":null},
    {"group":"Passing","code":"PA","key":"pass.pa","label":"PA Each Pass Attempted","legacy":null,"unit":"attempt","condition":null},
    {"group":"Passing","code":"PC","key":"pass.pc","label":"PC Every completions","legacy":null,"unit":"event","condition":null},
    {"group":"Passing","code":"INC","key":"pass.inc","label":"INC Every incomplete passes","legacy":null,"unit":"event","condition":null},
    {"group":"Passing","code":"PTD","key":"pass.ptd","label":"PTD TD Pass","legacy":"Pass TD","unit":"event","condition":null},
    {"group":"Passing","code":"PTD40","key":"pass.ptd40","label":"PTD40 40+ yard TD pass bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":40,"max":null}},
    {"group":"Passing","code":"PTD50","key":"pass.ptd50","label":"PTD50 50+ yard TD pass bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":50,"max":null}},
    {"group":"Passing","code":"PFD","key":"pass.pfd","label":"PFD Passing First Down","legacy":null,"unit":"event","condition":null},
    {"group":"Passing","code":"INT","key":"pass.int","label":"INT Interceptions Thrown","legacy":"Pass INT","unit":"event","condition":null},
    {"group":"Passing","code":"2PC","key":"pass.2pc","label":"2PC 2pt Passing Conversion","legacy":"Pass 2PT","unit":"event","condition":null},
    {"group":"Passing","code":"P300","key":"pass.p300","label":"P300 300-399 yard passing game","legacy":null,"unit":"award","condition":{"metric":"pass_yards","period":"game","min":300,"max":399}},
    {"group":"Passing","code":"P400","key":"pass.p400","label":"P400 400+ yard passing game","legacy":"Pass 400+ Bonus","unit":"award","condition":{"metric":"pass_yards","period":"game","min":400,"max":null}},
    {"group":"Passing","code":"SK","key":"pass.sk","label":"SK Sacked","legacy":"QB Sacked","unit":"event","condition":null},
    {"group":"Rushing","code":"RY","key":"rush.ry","label":"RY Every rushing yards","legacy":"Rush Yds","unit":"yard","condition":null},
    {"group":"Rushing","code":"RA","key":"rush.ra","label":"RA Every rushing attempts","legacy":null,"unit":"attempt","condition":null},
    {"group":"Rushing","code":"RTD","key":"rush.rtd","label":"RTD TD Rush","legacy":"Rush TD","unit":"event","condition":null},
    {"group":"Rushing","code":"RTD40","key":"rush.rtd40","label":"RTD40 40+ yard TD rush bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":40,"max":null}},
    {"group":"Rushing","code":"RTD50","key":"rush.rtd50","label":"RTD50 50+ yard TD rush bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":50,"max":null}},
    {"group":"Rushing","code":"RFD","key":"rush.rfd","label":"RFD Rushing First Down","legacy":null,"unit":"event","condition":null},
    {"group":"Rushing","code":"2PR","key":"rush.2pr","label":"2PR 2pt Rushing Conversion","legacy":"Rush 2PT","unit":"event","condition":null},
    {"group":"Rushing","code":"RY100","key":"rush.ry100","label":"RY100 100-199 yard rushing game","legacy":null,"unit":"award","condition":{"metric":"rush_yards","period":"game","min":100,"max":199}},
    {"group":"Rushing","code":"RY200","key":"rush.ry200","label":"RY200 200+ yard rushing game","legacy":null,"unit":"award","condition":{"metric":"rush_yards","period":"game","min":200,"max":null}},
    {"group":"Receiving","code":"REY","key":"rec.rey","label":"REY Every receiving yards","legacy":"Rec Yds","unit":"yard","condition":null},
    {"group":"Receiving","code":"REC","key":"rec.rec","label":"REC Every receptions","legacy":"Reception (PPR)","unit":"catch","condition":null},
    {"group":"Receiving","code":"RETD","key":"rec.retd","label":"RETD TD Reception","legacy":"Rec TD","unit":"event","condition":null},
    {"group":"Receiving","code":"RETD40","key":"rec.retd40","label":"RETD40 40+ yard TD rec bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":40,"max":null}},
    {"group":"Receiving","code":"RETD50","key":"rec.retd50","label":"RETD50 50+ yard TD rec bonus","legacy":null,"unit":"award","condition":{"metric":"td_distance","period":"play","min":50,"max":null}},
    {"group":"Receiving","code":"REFD","key":"rec.refd","label":"REFD Receiving First Down","legacy":null,"unit":"event","condition":null},
    {"group":"Receiving","code":"2PRE","key":"rec.2pre","label":"2PRE 2pt Receiving Conversion","legacy":"Rec 2PT","unit":"event","condition":null},
    {"group":"Receiving","code":"REY100","key":"rec.rey100","label":"REY100 100-199 yard receiving game","legacy":null,"unit":"award","condition":{"metric":"rec_yards","period":"game","min":100,"max":199}},
    {"group":"Receiving","code":"REY200","key":"rec.rey200","label":"REY200 200+ yard receiving game","legacy":"Rec 200+ Bonus","unit":"award","condition":{"metric":"rec_yards","period":"game","min":200,"max":null}},
    {"group":"Receiving","code":"RET","key":"rec.ret","label":"RET Receiving Target","legacy":null,"unit":"event","condition":null},
    {"group":"Kicking","code":"PAT","key":"kick.pat","label":"PAT Each PAT Made","legacy":"PAT Made","unit":"event","condition":null},
    {"group":"Kicking","code":"PATA","key":"kick.pata","label":"PATA Each PAT Attempted","legacy":null,"unit":"attempt","condition":null},
    {"group":"Kicking","code":"PATM","key":"kick.patm","label":"PATM Each PAT Missed","legacy":"PAT Missed","unit":"event","condition":null},
    {"group":"Kicking","code":"FGY","key":"kick.fgy","label":"FGY Every yards made","legacy":null,"unit":"yard","condition":null},
    {"group":"Kicking","code":"FGMY","key":"kick.fgmy","label":"FGMY Every yards missed","legacy":null,"unit":"yard","condition":null},
    {"group":"Kicking","code":"FGAY","key":"kick.fgay","label":"FGAY Every yards attempted","legacy":null,"unit":"yard","condition":null},
    {"group":"Kicking","code":"FG","key":"kick.fg","label":"FG Total FG Made","legacy":null,"unit":"event","condition":null},
    {"group":"Kicking","code":"FGA","key":"kick.fga","label":"FGA Total FG Attempted","legacy":null,"unit":"attempt","condition":null},
    {"group":"Kicking","code":"FGM","key":"kick.fgm","label":"FGM Total FG Missed","legacy":"FG Missed","unit":"event","condition":null},
    {"group":"Kicking","code":"FG0","key":"kick.fg0","label":"FG0 FG Made (0-39 yards)","legacy":"FG Made (0-39 yds)","unit":"award","condition":{"metric":"kick_distance","period":"kick","min":0,"max":39}},
    {"group":"Kicking","code":"FG40","key":"kick.fg40","label":"FG40 FG Made (40-49 yards)","legacy":"FG Made (40-49 yds)","unit":"award","condition":{"metric":"kick_distance","period":"kick","min":40,"max":49}},
    {"group":"Kicking","code":"FG50","key":"kick.fg50","label":"FG50 FG Made (50-59 yards)","legacy":"FG Made (50-59 yds)","unit":"award","condition":{"metric":"kick_distance","period":"kick","min":50,"max":59}},
    {"group":"Kicking","code":"FG60","key":"kick.fg60","label":"FG60 FG Made (60+ yards)","legacy":"FG Made (60+ yds)","unit":"award","condition":{"metric":"kick_distance","period":"kick","min":60,"max":null}},
    {"group":"Kicking","code":"FGA0","key":"kick.fga0","label":"FGA0 FG Attempted (0-39 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":0,"max":39}},
    {"group":"Kicking","code":"FGA40","key":"kick.fga40","label":"FGA40 FG Attempted (40-49 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":40,"max":49}},
    {"group":"Kicking","code":"FGA50","key":"kick.fga50","label":"FGA50 FG Attempted (50-59 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":50,"max":59}},
    {"group":"Kicking","code":"FGA60","key":"kick.fga60","label":"FGA60 FG Attempted (60+ yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":60,"max":null}},
    {"group":"Kicking","code":"FGM0","key":"kick.fgm0","label":"FGM0 FG Missed (0-39 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":0,"max":39}},
    {"group":"Kicking","code":"FGM40","key":"kick.fgm40","label":"FGM40 FG Missed (40-49 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":40,"max":49}},
    {"group":"Kicking","code":"FGM50","key":"kick.fgm50","label":"FGM50 FG Missed (50-59 yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":50,"max":59}},
    {"group":"Kicking","code":"FGM60","key":"kick.fgm60","label":"FGM60 FG Missed (60+ yards)","legacy":null,"unit":"award","condition":{"metric":"kick_distance","period":"kick","min":60,"max":null}},
    {"group":"D/ST","code":"KR","key":"dst.kr","label":"KR Every kickoff return yards","legacy":null,"unit":"yard","condition":null},
    {"group":"D/ST","code":"PR","key":"dst.pr","label":"PR Every punt return yards","legacy":null,"unit":"yard","condition":null},
    {"group":"D/ST","code":"SK","key":"dst.sk","label":"SK Every sacks","legacy":"D/ST Sacks","unit":"event","condition":null},
    {"group":"D/ST","code":"TK","key":"dst.tk","label":"TK Every total tackles","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"INTTD","key":"dst.inttd","label":"INTTD Interception Return TD","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"FRTD","key":"dst.frtd","label":"FRTD Fumble Return TD","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"KRTD","key":"dst.krtd","label":"KRTD Kickoff Return TD","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"PRTD","key":"dst.prtd","label":"PRTD Punt Return TD","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"BLKKRTD","key":"dst.blkkrtd","label":"BLKKRTD Blocked Punt or FG return for TD","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"BLKK","key":"dst.blkk","label":"BLKK Blocked Punt, PAT or FG","legacy":"D/ST Blocked Kick","unit":"event","condition":null},
    {"group":"D/ST","code":"INT","key":"dst.int","label":"INT Each Interception","legacy":"D/ST Def INT","unit":"event","condition":null},
    {"group":"D/ST","code":"FR","key":"dst.fr","label":"FR Each Fumble Recovered","legacy":"D/ST Fumble Rec","unit":"event","condition":null},
    {"group":"D/ST","code":"FF","key":"dst.ff","label":"FF Each Fumble Forced","legacy":"D/ST Forced Fumble","unit":"event","condition":null},
    {"group":"D/ST","code":"SF","key":"dst.sf","label":"SF Each Safety","legacy":"D/ST Safety","unit":"event","condition":null},
    {"group":"D/ST","code":"ST","key":"dst.st","label":"ST Stuffs","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"PD","key":"dst.pd","label":"PD Passes Defensed","legacy":null,"unit":"event","condition":null},
    {"group":"D/ST","code":"PA","key":"dst.pa","label":"PA Points Allowed","legacy":null,"unit":"point","condition":null},
    {"group":"D/ST","code":"PA0","key":"dst.pa0","label":"PA0 0 points allowed","legacy":"D/ST 0 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":0,"max":0}},
    {"group":"D/ST","code":"PA1","key":"dst.pa1","label":"PA1 1-6 points allowed","legacy":"D/ST 1-6 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":1,"max":6}},
    {"group":"D/ST","code":"PA7","key":"dst.pa7","label":"PA7 7-13 points allowed","legacy":"D/ST 7-13 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":7,"max":13}},
    {"group":"D/ST","code":"PA14","key":"dst.pa14","label":"PA14 14-17 points allowed","legacy":"D/ST 14-17 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":14,"max":17}},
    {"group":"D/ST","code":"PA18","key":"dst.pa18","label":"PA18 18-21 points allowed","legacy":null,"unit":"award","condition":{"metric":"points_allowed","period":"game","min":18,"max":21}},
    {"group":"D/ST","code":"PA22","key":"dst.pa22","label":"PA22 22-27 points allowed","legacy":null,"unit":"award","condition":{"metric":"points_allowed","period":"game","min":22,"max":27}},
    {"group":"D/ST","code":"PA28","key":"dst.pa28","label":"PA28 28-34 points allowed","legacy":"D/ST 28-34 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":28,"max":34}},
    {"group":"D/ST","code":"PA35","key":"dst.pa35","label":"PA35 35-45 points allowed","legacy":"D/ST 35-45 Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":35,"max":45}},
    {"group":"D/ST","code":"PA46","key":"dst.pa46","label":"PA46 46+ points allowed","legacy":"D/ST 46+ Pts Allowed","unit":"award","condition":{"metric":"points_allowed","period":"game","min":46,"max":null}},
    {"group":"D/ST","code":"YA","key":"dst.ya","label":"YA Yards Allowed","legacy":null,"unit":"yard","condition":null},
    {"group":"D/ST","code":"YA100","key":"dst.ya100","label":"YA100 Less than 100 total yards allowed","legacy":"D/ST <100 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":null,"max":99}},
    {"group":"D/ST","code":"YA199","key":"dst.ya199","label":"YA199 100-199 total yards allowed","legacy":"D/ST 100-199 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":100,"max":199}},
    {"group":"D/ST","code":"YA299","key":"dst.ya299","label":"YA299 200-299 total yards allowed","legacy":"D/ST 200-299 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":200,"max":299}},
    {"group":"D/ST","code":"YA349","key":"dst.ya349","label":"YA349 300-349 total yards allowed","legacy":"D/ST 300-349 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":300,"max":349}},
    {"group":"D/ST","code":"YA399","key":"dst.ya399","label":"YA399 350-399 total yards allowed","legacy":"D/ST 350-399 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":350,"max":399}},
    {"group":"D/ST","code":"YA449","key":"dst.ya449","label":"YA449 400-449 total yards allowed","legacy":"D/ST 400-449 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":400,"max":449}},
    {"group":"D/ST","code":"YA499","key":"dst.ya499","label":"YA499 450-499 total yards allowed","legacy":"D/ST 450-499 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":450,"max":499}},
    {"group":"D/ST","code":"YA549","key":"dst.ya549","label":"YA549 500-549 total yards allowed","legacy":"D/ST 500-549 Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":500,"max":549}},
    {"group":"D/ST","code":"YA550","key":"dst.ya550","label":"YA550 550+ total yards allowed","legacy":"D/ST 550+ Yds Allowed","unit":"award","condition":{"metric":"yards_allowed","period":"game","min":550,"max":null}},
    {"group":"D/ST","code":"2PTRET","key":"dst.2ptret","label":"2PTRET 2pt Return","legacy":"D/ST Def 2PT Return","unit":"event","condition":null},
    {"group":"D/ST","code":"1PSF","key":"dst.1psf","label":"1PSF 1pt Safety","legacy":"D/ST Def 1PT Safety","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"KR","key":"misc.kr","label":"KR Every kickoff return yards","legacy":"Kickoff Return Yds","unit":"yard","condition":null},
    {"group":"Miscellaneous","code":"PR","key":"misc.pr","label":"PR Every punt return yards","legacy":"Punt Return Yds","unit":"yard","condition":null},
    {"group":"Miscellaneous","code":"KRTD","key":"misc.krtd","label":"KRTD Kickoff Return TD","legacy":"KR TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"PRTD","key":"misc.prtd","label":"PRTD Punt Return TD","legacy":"PR TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"FTD","key":"misc.ftd","label":"FTD Fumble Recovered for TD","legacy":"Fumble Rec TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"FUM","key":"misc.fum","label":"FUM Total Fumbles","legacy":"Fumble","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"FUML","key":"misc.fuml","label":"FUML Total Fumbles Lost","legacy":"Fumble Lost","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"TW","key":"misc.tw","label":"TW Team Win","legacy":null,"unit":"event","condition":null},
    {"group":"Miscellaneous","code":"TL","key":"misc.tl","label":"TL Team Loss","legacy":null,"unit":"event","condition":null},
    {"group":"Miscellaneous","code":"INTTD","key":"misc.inttd","label":"INTTD Interception Return TD","legacy":"INT Return TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"FRTD","key":"misc.frtd","label":"FRTD Fumble Return TD","legacy":"Fumble Return TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"BLKKRTD","key":"misc.blkkrtd","label":"BLKKRTD Blocked Punt or FG return for TD","legacy":"Blocked Kick Return TD","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"2PTRET","key":"misc.2ptret","label":"2PTRET 2pt Return","legacy":"Def 2PT Return","unit":"event","condition":null},
    {"group":"Miscellaneous","code":"1PSF","key":"misc.1psf","label":"1PSF 1pt Safety","legacy":"Def 1PT Safety","unit":"event","condition":null},
    {"group":"Defensive Players","code":"SK","key":"idp.sk","label":"SK Every sacks","legacy":"Sacks","unit":"event","condition":null},
    {"group":"Defensive Players","code":"TK","key":"idp.tk","label":"TK Every total tackles","legacy":"Total Tackles","unit":"event","condition":null},
    {"group":"Defensive Players","code":"BLKK","key":"idp.blkk","label":"BLKK Blocked Punt, PAT or FG","legacy":"Blocked Kick","unit":"event","condition":null},
    {"group":"Defensive Players","code":"INT","key":"idp.int","label":"INT Each Interception","legacy":"Def INT","unit":"event","condition":null},
    {"group":"Defensive Players","code":"FR","key":"idp.fr","label":"FR Each Fumble Recovered","legacy":"Fumble Rec","unit":"event","condition":null},
    {"group":"Defensive Players","code":"FF","key":"idp.ff","label":"FF Each Fumble Forced","legacy":"Forced Fumble","unit":"event","condition":null},
    {"group":"Defensive Players","code":"SF","key":"idp.sf","label":"SF Each Safety","legacy":"Safety","unit":"event","condition":null},
    {"group":"Defensive Players","code":"TKA","key":"idp.tka","label":"TKA Assisted Tackles","legacy":"Assisted Tackles","unit":"event","condition":null},
    {"group":"Defensive Players","code":"TKS","key":"idp.tks","label":"TKS Solo Tackles","legacy":"Solo Tackles","unit":"event","condition":null},
    {"group":"Defensive Players","code":"ST","key":"idp.st","label":"ST Stuffs","legacy":null,"unit":"event","condition":null},
    {"group":"Defensive Players","code":"PD","key":"idp.pd","label":"PD Passes Defensed","legacy":"Passes Defended","unit":"event","condition":null},
    {"group":"Team","code":"TW","key":"team.tw","label":"TW Team Win","legacy":null,"unit":"event","condition":null},
    {"group":"Team","code":"TL","key":"team.tl","label":"TL Team Loss","legacy":null,"unit":"event","condition":null},
    {"group":"Team","code":"TIE","key":"team.tie","label":"TIE Team Tie","legacy":null,"unit":"event","condition":null},
    {"group":"Team","code":"PTS","key":"team.pts","label":"PTS Points Scored","legacy":null,"unit":"point","condition":null},
    {"group":"Team","code":"WM25","key":"team.wm25","label":"WM25 25+ point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":25,"max":null}},
    {"group":"Team","code":"WM20","key":"team.wm20","label":"WM20 20-24 point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":20,"max":24}},
    {"group":"Team","code":"WM15","key":"team.wm15","label":"WM15 15-19 point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":15,"max":19}},
    {"group":"Team","code":"WM10","key":"team.wm10","label":"WM10 10-14 point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":10,"max":14}},
    {"group":"Team","code":"WM5","key":"team.wm5","label":"WM5 5-9 point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":5,"max":9}},
    {"group":"Team","code":"WM1","key":"team.wm1","label":"WM1 1-4 point Win Margin","legacy":null,"unit":"award","condition":{"metric":"win_margin","period":"game","min":1,"max":4}},
    {"group":"Team","code":"LM1","key":"team.lm1","label":"LM1 1-4 point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":1,"max":4}},
    {"group":"Team","code":"LM5","key":"team.lm5","label":"LM5 5-9 point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":5,"max":9}},
    {"group":"Team","code":"LM10","key":"team.lm10","label":"LM10 10-14 point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":10,"max":14}},
    {"group":"Team","code":"LM15","key":"team.lm15","label":"LM15 15-19 point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":15,"max":19}},
    {"group":"Team","code":"LM20","key":"team.lm20","label":"LM20 20-24 point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":20,"max":24}},
    {"group":"Team","code":"LM25","key":"team.lm25","label":"LM25 25+ point Loss Margin","legacy":null,"unit":"award","condition":{"metric":"loss_margin","period":"game","min":25,"max":null}},
    {"group":"Punting","code":"PT","key":"punt.pt","label":"PT Net Punts","legacy":null,"unit":"event","condition":null},
    {"group":"Punting","code":"PTY","key":"punt.pty","label":"PTY Punt Yards","legacy":null,"unit":"yard","condition":null},
    {"group":"Punting","code":"PT10","key":"punt.pt10","label":"PT10 Punts Inside the 10","legacy":null,"unit":"award","condition":{"metric":"inside_yard_line","period":"punt","min":null,"max":9}},
    {"group":"Punting","code":"PT20","key":"punt.pt20","label":"PT20 Punts Inside the 20","legacy":null,"unit":"award","condition":{"metric":"inside_yard_line","period":"punt","min":null,"max":19}},
    {"group":"Punting","code":"PTB","key":"punt.ptb","label":"PTB Blocked Punts","legacy":null,"unit":"event","condition":null},
    {"group":"Punting","code":"PTR","key":"punt.ptr","label":"PTR Punts Returned","legacy":null,"unit":"event","condition":null},
    {"group":"Punting","code":"PTRY","key":"punt.ptry","label":"PTRY Punt Return Yards","legacy":null,"unit":"yard","condition":null},
    {"group":"Punting","code":"PTTB","key":"punt.pttb","label":"PTTB Touchbacks","legacy":null,"unit":"event","condition":null},
    {"group":"Punting","code":"PTFC","key":"punt.ptfc","label":"PTFC Fair Catches","legacy":null,"unit":"event","condition":null},
    {"group":"Punting","code":"PTA44","key":"punt.pta44","label":"PTA44 Punt Average 44.0+","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":44,"max":null}},
    {"group":"Punting","code":"PTA42","key":"punt.pta42","label":"PTA42 Punt Average 42.0-43.9","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":42,"max":42.9}},
    {"group":"Punting","code":"PTA40","key":"punt.pta40","label":"PTA40 Punt Average 40.0-41.9","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":40,"max":40.9}},
    {"group":"Punting","code":"PTA38","key":"punt.pta38","label":"PTA38 Punt Average 38.0-39.9","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":38,"max":38.9}},
    {"group":"Punting","code":"PTA36","key":"punt.pta36","label":"PTA36 Punt Average 36.0-37.9","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":36,"max":36.9}},
    {"group":"Punting","code":"PTA34","key":"punt.pta34","label":"PTA34 Punt Average 34.0-35.9","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":34,"max":34.9}},
    {"group":"Punting","code":"PTA33","key":"punt.pta33","label":"PTA33 Punt Average 33.9 or less","legacy":null,"unit":"award","condition":{"metric":"punt_average","period":"game","min":null,"max":33.9}}
  ];
  const modeRe=/position.specific|custom by position|same for all positions|by position|different (?:for|by)|customize.*position|individual positions/i;
  const scopeOf=t=>{
    const k=tidy(t).toUpperCase().replace(/:$/,'').replace(/^(?:RUNNING BACKS?|QUARTERBACKS?|WIDE RECEIVERS?|TIGHT ENDS?) \((RB|QB|WR|TE)\)$/,'$1');
    if(/^(ALL POSITIONS|SAME FOR ALL POSITIONS)$/.test(k))return 'ALL';
    if(/^(OTHER|OTHERS|ALL OTHER POSITIONS|OTHER POSITIONS|NON-RB)$/.test(k))return 'OTHER';
    if(/^(QB|RB|WR|TE|K|LB|DB|DL|CB|DT|DE|S|D\/ST|FLEX)$/.test(k))return k;
    return ({'RUNNING BACKS':'RB','RUNNING BACK':'RB','QUARTERBACKS':'QB','WIDE RECEIVERS':'WR','TIGHT ENDS':'TE'})[k]||null;
  };
  // Candidate identities require a matching label and a compatible section.
  const canon=t=>tidy(t).replace(/[·*]/g,' ').replace(/\s+/g,' ').replace(/Every [0-9.]+ /i,'Every ').trim().toLowerCase();
  function normalize(rows){
    const buckets=new Map();
    for(const d of dictionary){
      const k=canon(d.label);
      if(!buckets.has(k))buckets.set(k,[]);
      buckets.get(k).push(d);
    }
    const seen=new Map();
    let start=0;
    while(start<rows.length){
      const source=rows[start].group;
      let end=start+1;
      while(end<rows.length && rows[end].group===source)end++;
      const block=rows.slice(start,end);
      const has=c=>block.some(r=>canon(r.name).split(' ')[0]===c);
      const defense=source==='Kicking' && has('pa0') && has('ya100') && has('sk');
      const team=source==='Defensive Players' && has('tie') && has('wm25') && has('lm25');
      for(const r of block){
        r.rawGroup=source;
        const section=/^(?:team defense|defense.*special|d\/st)/i.test(source)?'D/ST':/^head coach/i.test(source)?'Team':source;
        const options=buckets.get(canon(r.name))||[];
        let d=options.find(x=>x.group===section);
        // Only match a known Every label if both the selected quantity and section agree.
        if(!d&&r.options.length===1){
          const m=canon(r.name).match(/^([a-z]+)([1-9]\d*) (every .+)$/);
          const literal=r.name.match(/\bevery\s+(\d+(?:\.\d+)?)\b/i);
          if(m&&Number(m[2])===Number(r.options[0])&&(!literal||Number(literal[1])===Number(m[2]))){
            const hits=(buckets.get(m[1]+' '+m[3])||[]).filter(x=>x.group===section&&x.code.toLowerCase()===m[1]&&!x.condition);
            if(hits.length===1)d=hits[0];
          }
        }
        r.via=d?'section':'unknown';
        if(!d && (defense||team)){
          d=options.find(x=>x.group===(defense?'D/ST':'Team'));
          if(d){r.via='inferred';r.issues.push('分类推断 · 核对原页');}
        }
        r.code=d?.code||r.name.match(/^[A-Z0-9]{2,12}\b/)?.[0]||null;
        r.key=d?.key||null;
        r.group=d?.group||source;
        r.subject=d?r.key.split('.')[0]:null;
        r.stat=d?.legacy||null;
        r.condition=d?.condition||null;
        r.unit=d?.unit||'unknown';
        if(r.scope==='UNKNOWN' && d && !['pass','rush','rec'].includes(r.subject)){
          r.scope='UNSPECIFIED';
          r.scopeBasis='no-position-evidence';
        }else r.scopeBasis=r.scope==='UNKNOWN'?'unknown':'page';
        if(r.stat==='Rush Yds' && ['RB','OTHER'].includes(r.scope))r.stat+=' ('+(r.scope==='RB'?'RB':'Other')+')';
        r.statId=r.stat?catalog[r.stat]||null:null;
        if(r.signal && r.signal!==r.statId)r.issues.push('页面编号需复核');
        const quantities=r.options.filter(v=>num.test(v)&&Number(v)>0);
        const literal=r.name.match(/\bevery\s+(\d+(?:\.\d+)?)\b/i);
        const every=/\bevery\b/i.test(r.name);
        r.per=every?(quantities.length===1?Number(quantities[0]):literal&&+literal[1]>0?+literal[1]:null):d?1:null;
        if(!r.key)r.issues.push('未映射 · 保留原项');
        if(r.scope==='UNKNOWN')r.issues.push('位置未确认');
        if(r.enabled===null)r.issues.push('勾选不明');
        if(r.points===null)r.issues.push('分值不明');
        if(!r.per||quantities.length>1||(!every&&quantities.length))r.issues.push('计量需核对');
        if(r.options.some(t=>!num.test(t)&&!scopeOf(t)))r.issues.push('附加选项');
        if(r.condition && r.condition.metric==='td_distance')r.issues.push('奖励叠加待确认');
        if(r.key==='rec.rec' && r.enabled===false)r.issues.push('请对照 ESPN 的 REC 勾选状态');
        if(r.key){
          const identity=JSON.stringify([r.key,r.scope]);
          if(seen.has(identity)){
            for(const a of [seen.get(identity),r])if(!a.issues.includes('重复身份'))a.issues.push('重复身份');
          }else seen.set(identity,r);
        }
      }
      start=end;
    }
    return rows;
  }
  const isSwitch=e=>e.matches('input[type=checkbox],[role=checkbox],[role=switch]');
  const isMenu=e=>e.matches('select,[role=combobox],[aria-haspopup=listbox]');
  const option=e=>e.tagName==='SELECT'?tidy(e.selectedOptions[0]?.textContent || e.value):
    tidy(e.getAttribute('aria-valuetext')||text(e)||e.value).slice(0,80);
  const raw=e=>tidy(e.getAttribute('aria-valuenow')??e.value??text(e)).replace('−','-');
  function checked(e){
    if(!e||e.indeterminate)return null;
    if(typeof e.checked==='boolean')return e.checked;
    const v=e.getAttribute('aria-checked');
    return v==='true'?true:v==='false'?false:null;
  }
  function scan(area) {
    const rows=new Map();
    const hs=all(area,headings+',tr').filter(h=>visible(h) && (!h.matches('tr') ||
      (!h.querySelector(controls) && h.cells.length===1 && category.test(text(h)))));
    if(settingsPage()){
      const labels=all(area,'b,strong,span,div,button').filter(e=>e.childElementCount===0 && visible(e) &&
        /^(Passing|Rushing|Receiving|Kicking|Returning|Team Defense|Defense|Team|Head Coach|Team Defense \/ Special Teams|Team Defense and Special Teams|Defensive Players|Individual Defensive Players|Miscellaneous|Special Teams|Other|IDP|D\/ST|Punting|Defense \/ Special Teams)$/i.test(text(e)));
      hs.push(...labels);
      for(let i=hs.length-1;i>=0;i--)if(scopeOf(text(hs[i]))&&!/^D\/ST$/i.test(text(hs[i])))hs.splice(i,1);
      hs.sort((a,b)=>a===b?0:(a.compareDocumentPosition(b)&4)?-1:1);
    }
    const candidates=all(area,controls).filter(e=>!e.closest(exclude) &&
      !e.matches('[type=password],[type=hidden]') && !/password|email|search|token/i.test(e.name||''));
    const native=new Set(candidates.filter(e=>e.matches('input,select')));
    for(const e of candidates) {
      if (!native.has(e) && e.querySelector('input,select')) continue;
      const row=rowFor(e,area);
      if(!rows.has(row)) rows.set(row,[]);
      rows.get(row).push(e);
    }
    const results=[], modes=[], extraMenus=[];
    const markers=all(area,'span,div,strong,b,h3,h4,h5,th,legend').filter(e=>!e.childElementCount && visible(e) && scopeOf(text(e)));
    let hidden=0;
    for(const [row,els] of rows) {
      if(!visible(row) || row.closest('[hidden]')) {hidden++;continue;}
      const shown=els.filter(e=>visible(e) || (['checkbox','radio'].includes(e.type) && Array.from(e.labels||[]).some(visible)));
      if(!shown.length){hidden++;continue;}
      const group=hs.filter(h=>!h.contains(row) && !row.contains(h) && (h.compareDocumentPosition(row)&4) && !scoreTitle.test(text(h))).pop();
      const groupName=text(group).slice(0,80)||'未识别分类';
      const cells=all(row,'th,td,[role=rowheader],[role=cell]');
      const useful=s=>s && !num.test(s) && !/^(points?|pts?|value|enabled?|分值|启用|on|off)$/i.test(s);
      const name=cells.map(plain).filter(useful).join(' · ') || plain(row) || shown.map(label).find(useful) || '';
      const items=shown.filter(isMenu).map(option);
      const mode=items.find(t=>modeRe.test(t));
      if(mode && !shown.some(isSwitch) && shown.every(isMenu)){
        const entry={group:groupName,value:mode};modes.push(entry);positionBoxes.set(entry,shown[0]);continue;
      }
      if(shown.every(isMenu)&&!shown.some(e=>e.hasAttribute('data-stat-id'))&&!/every|yards?|bonus|points?|attempt/i.test(name)){
        extraMenus.push((name||items.join(' / ')).slice(0,50));continue;
      }
      const toggles=shown.filter(isSwitch);
      const fields=shown.filter(e=>!isMenu(e)&&!isSwitch(e)&&!e.matches('[type=radio],[role=radio]'));
      if(!toggles.length && !fields.length && !items.length && !name)continue;
      const issues=[];
      const enabled=toggles.length===1?checked(toggles[0]):null;
      const value=fields.length===1?raw(fields[0]):'';
      const points=num.test(value)&&Number.isFinite(Number(value))?Number(value):null;
      const prior=markers.filter(m=>(m.compareDocumentPosition(row)&4)&&(!group || (group.compareDocumentPosition(m)&4))&&!m.closest('tr[data-stat-id]')).pop();
      const last=modes.filter(m=>m.group===groupName).pop();
      const scope=items.map(scopeOf).find(Boolean)||scopeOf(text(prior))||scopeOf(last?.value||'')||'UNKNOWN';
      const signal=[row,...shown].map(e=>e.getAttribute('data-stat-id')||e.getAttribute('data-statid')).find(v=>v && /^\d+$/.test(v))||null;
      if(!useful(name)) issues.push('名称不明');
      if(els.some(e=>!shown.includes(e) && !(isMenu(e)&&items.includes(option(e)))))issues.push('含未核实隐藏控件');
      if(shown.some(e=>e.matches('[type=radio],[role=radio]')))issues.push('单选需确认');
      results.push({group:groupName,name:name||'未知项目',scope,enabled,points,signal,
        locked:shown.some(e=>e.matches(':disabled,[readonly],[aria-disabled=true],[aria-readonly=true]')),
        options:items,values:fields.map(e=>num.test(raw(e))?raw(e):null),issues});
      const sel=shown.filter(isMenu);
      if(sel.length===1&&sel[0].tagName==='SELECT'&&/\bevery\b/i.test(name))unitBoxes.set(results[results.length-1],sel[0]);
      if(toggles.length===1)boxesByRule.set(results[results.length-1],toggles[0]);
      if(fields.length===1)fieldsByRule.set(results[results.length-1],fields[0]);
    }
    normalize(results);
    return {results,modes,hidden,extraMenus,folds:foldCandidates(area).length};
  }
  const host=document.createElement('div');
  host.id=id;
  const ui=host.attachShadow({mode:'open'});
  ui.innerHTML=`<style>
  :host{all:initial;position:fixed;left:14px;bottom:76px;z-index:2147483647;font:14px/1.5 system-ui,sans-serif;color:#eaf4fa}
  *{box-sizing:border-box}button{cursor:pointer;border:0;background:#92edd4;color:#072e32;font:inherit;font-weight:700;border-radius:10px;padding:10px 15px}
  button:hover{filter:brightness(.93)}button:focus-visible{outline:3px solid #ffc878}
  section,#open{box-shadow:0 6px 24px #0004}section{width:min(432px,calc(100vw - 28px));background:#101e30;padding:16px;border:1px solid #385169;border-radius:16px;max-height:88vh;overflow:auto}
  header,footer{display:flex;align-items:center;justify-content:space-between;gap:8px}
  #close{background:transparent;color:white;padding:4px 9px;font-size:18px}
  #summary{font-weight:700;color:#92edd4;margin:12px 0 6px}p,small{font-size:12px;color:#bbcddc}p{margin:6px 0 12px}
  #list{max-height:47vh;overflow:auto;overscroll-behavior:contain}article{padding:9px 4px;border-top:1px solid #304055;overflow-wrap:anywhere}
  select,textarea{background:#172d44;color:white;border:1px solid #48617a;padding:6px;border-radius:6px}textarea{width:100%;height:110px}details{margin-top:8px}summary{cursor:pointer}b,small{display:block}.warn{color:#ffca82}footer{margin-top:12px}
  :host{bottom:clamp(10px,7vh,64px)}section{max-height:88vh;width:min(454px,calc(100vw - 28px));overscroll-behavior:contain;background:#101d2e}
  header strong{letter-spacing:.3px}header small{letter-spacing:1.5px;color:#91d8c8;font-size:10px}
  #summary{display:grid;grid-template-columns:repeat(4,1fr);background:#192c41;border-radius:12px;padding:10px 0;text-align:center}
  #summary span{font-size:21px}#summary small{font-weight:400}button{padding:8px 12px;font-size:13px}
  .soft{background:#253a50;color:#e2efff}input,textarea,select{font:inherit;max-width:100%;min-width:0}
  input{display:block;border:1px solid #415b74;border-radius:8px;padding:8px;background:#152639;color:white;width:100%;margin:4px 0 8px}
  label{display:block;color:#c9dbe7;font-size:13px}input::placeholder{color:#9db2c5}
  #make{width:100%;padding:11px}#alert{color:#ffd08a}#status{color:#92edd4}#status.error{color:#ffaaa5}
  #locators button{margin:0 4px 6px 0;text-align:left}#token{height:60px;font:12px monospace}
  #output{padding:10px;background:#162d3e;border-radius:10px}#output button{margin:4px 4px 0 0}
  details{border-top:1px solid #34485d;padding-top:10px;margin-top:12px}summary{font-weight:650}
  #group{flex:1}#list{max-height:34vh}#filtered{display:block;margin-top:6px}#list:not(.tech) .technical{display:none}
  #advanced input{display:inline;width:auto}#mark{position:fixed;pointer-events:none;border:3px solid #ffb64d;border-radius:6px;box-shadow:0 0 0 5px #ffb64d40}
  nav{display:flex;gap:6px;margin:12px 0}nav button{flex:1}nav [aria-pressed=false]{background:#253a50;color:#c6d8ed}
  #receive{overflow-wrap:anywhere}#incoming{max-height:32vh;overflow:auto;overscroll-behavior:contain}
  #received{background:#172d44;padding:12px;border-radius:12px}#seedName{font-size:17px;color:#92edd4}
  #paste{height:84px}#categories{width:100%;margin:10px 0}#message{color:#ffd08a}
  #diffPane{overflow-wrap:anywhere}#targetName{display:block;margin:6px 0;font-size:16px}
  #diffTotals{padding:12px;background:#1b3545;color:#92edd4;border-radius:10px;font-weight:700}
  #diffRows{max-height:42vh;overflow:auto;overscroll-behavior:contain;font-size:13px}
  #diffCount{margin:10px 0}#diffPane select{flex:1}#compareButton{width:100%;margin-top:8px}
  .desired{color:#92edd4}nav button{padding:9px 3px}
  .toggleOne{margin-top:8px}.fillOne{display:block;margin:8px 0 0;background:#ffcd83;color:#382309}#entries small,#editStatus, #diffRows small{overflow-wrap:anywhere}#editStatus:empty{display:none}#undo{margin-top:5px}
[hidden]{display:none!important}section{width:min(494px,calc(100vw - 28px));padding:16px;background:#0e1928;scrollbar-color:#40576e #101d2e}
header strong{font-size:17px;flex:1}header small{font-size:10px}button{border-radius:8px;min-height:36px}
nav{background:#172739;border-radius:10px;padding:4px;gap:3px}nav [aria-pressed=false]{background:transparent}
#sourceFile{border:1px dashed #518e91;background:#142f3b;padding:20px 12px;cursor:pointer;color:#c8e9e7}
#sourceFile::file-selector-button{background:#98ecd6;color:#0a2b30;border:0;border-radius:6px;padding:9px 13px;margin-right:10px;cursor:pointer}
#receive h3{font-size:18px;margin:18px 0 4px}#receive p{font-size:13px}#diffTotals{display:flex;justify-content:space-around;gap:4px;flex-wrap:wrap;font-size:13px;text-align:center;background:#172c3f}
#diffTotals b{font-size:21px;line-height:1.35}#diffTotals span{color:#c4d6e7;font-weight:400;font-size:12px}#diffTotals span:nth-child(2) b{color:#92edd4}
#cross{background:transparent!important;padding:0!important}#crossInfo{font-size:12px;color:#c5d9e9}#crossNote{margin:6px 0}
#batchOpen{width:100%;margin-top:10px;padding:11px}#batchList label{cursor:pointer}input[type=checkbox]{accent-color:#84e6ce}
#batchList input{display:inline-block;vertical-align:middle}#reviewValue{display:block;font-size:14px!important;color:#a0ebda;margin:6px 0}
#batchProgress:not(:empty){background:#19364a;border-left:3px solid #88e4cf;margin:10px 0;padding:10px;font-weight:600}
#pauseBatch,#batchStop,#rollback,#undo{margin:5px 4px 5px 0}#batchStop{background:#ffc38c}#rollback{background:#9ee9d7}
#diffRows article{background:#182a3e;border:0;border-radius:10px;padding:12px;margin:0 0 8px}
#diffRows article button{margin-top:6px}#reviewBox{max-height:76vh;overflow:auto}#decision{position:sticky;bottom:0;padding:8px 0;background:#20364b;display:flex;flex-wrap:wrap;gap:6px}#acceptEdit{flex:1}
#pendingSummary{margin-top:8px}#pendingSummary.good{color:#94ddc9}#log,#batchReport{font-size:13px}#quick{display:flex;gap:6px;flex-wrap:wrap}
#quick button{min-height:30px;font-size:12px}#quick input{width:100%}
@media(max-width:410px){section{padding:11px}header strong{font-size:14px}#diffTotals{padding:8px 3px}#diffTotals b{font-size:17px}button{padding:7px 9px}}

:host{left:auto;right:auto;bottom:auto;top:12px;width:max-content;max-width:calc(100vw - 16px)}
section{max-height:calc(100vh - 24px);padding-top:0}
header{position:sticky;top:0;z-index:5;background:#0e1928;padding:11px 0;cursor:grab;touch-action:none;user-select:none;border-bottom:1px solid #2b4158;gap:4px}
header:active{cursor:grabbing}header button{min-height:32px;padding:6px 8px;font-size:12px}header strong{font-size:15px}header strong:focus-visible{outline:2px solid #92edd4}
#hint{padding:10px 12px;margin:10px 0;border-radius:10px;background:#182e45;color:#b8dbff;font-size:13px;overflow-wrap:anywhere}
#hint.ok{color:#9debd4;background:#143738}#hint.warn{color:#ffda91;background:#3a3024}#hint.bad{color:#ffb7af;background:#402a34}
#hintNext{color:inherit;margin-top:3px}#inspect{margin-top:6px}
section.running #undo,section.running #rollback,section.running #diffPane,section.running nav,section.running #again,section.running #close,section.running #editStatus{display:none!important}
section.mini{width:min(315px,calc(100vw - 28px));padding:0 10px 8px}
section.mini>:not(header):not(#meter):not(#elapsed):not(#pauseBatch):not(#batchStop):not(#batchProgress){display:none!important}
section.mini header small,section.mini #again,section.mini #close{display:none}
section.mini header strong{font-size:13px}section.mini #batchProgress{font-size:12px;overflow-wrap:anywhere}
@media(max-width:455px){header{flex-wrap:wrap}header strong{font-size:13px}header small{letter-spacing:0}header button{padding:5px}#close{padding:3px}}

.shareBox,.seedCard{overflow-wrap:anywhere}.shareBox button,.seedCard button{padding:6px 9px;min-height:32px;margin:4px 4px 0 0;font-size:12px}
.seedCard{background:#172d42;padding:12px;border-radius:12px;margin-top:10px}
.seedCard .danger{background:#ffb8ad}.feedback,#shelfStatus{color:#ffd28c}
#shelfRows{max-height:45vh;overflow:auto}#shelf summary,#shareIncoming summary{color:#9debd4}
.shareBox textarea{height:70px}#shareMade{margin-bottom:8px}
</style><button id="open" type="button">JFFL · 计分种子 0.6-C.1</button>
  <section hidden><header><strong tabindex="0" title="拖动窗口或用方向键移动"><small>⠿ 拖动　/　JFFL</small>计分迁移 · 0.6-C.1</strong><button id="fold" aria-expanded="true">收起</button><button class="soft" type="button" id="again">重新读取</button><button id="close" type="button" aria-label="关闭">×</button></header><div id="hint" role="status"><b id="hintTitle"></b><small id="hintNext"></small><button hidden id="inspect" class="soft">查看诊断</button></div><div hidden id="reviewBox" role="group" aria-labelledby="reviewTitle" style="background:#20364b;padding:12px;border-radius:10px;margin:10px 0"><b id="reviewTitle"></b><strong id="reviewValue" style="font-size:19px"></strong><p class="warn" id="reviewRisk"></p><div id="batchList" hidden style="max-height:32vh;overflow:auto"></div><div id="decision"><button type="button" id="cancelEdit" class="soft">取消</button> <button type="button" id="acceptEdit"></button></div></div><div id="batchProgress" role="status"></div><progress id="meter" hidden style="width:100%;accent-color:#9cebd8"></progress><small id="elapsed" role="status"></small><button type="button" class="soft" hidden id="pauseBatch">暂停</button> <button type="button" hidden id="batchStop">停止后续操作</button><p id="editStatus" class="warn" role="status"></p><button type="button" hidden id="undo" class="soft">撤销</button>
  <button type="button" hidden id="rollback">撤销整批</button>
  <details hidden id="batchReport"><summary id="reportTitle">批量报告</summary><button class="soft" type="button" id="saveReport">导出报告 JSON</button><div id="reportBody" style="max-height:28vh;overflow:auto"></div></details>
  <button id="stopManual" class="soft" hidden>停止手动诊断</button><small hidden id="pendingSummary" class="warn"></small>
  <details id="log"><summary id="logTitle">本页操作记录与诊断 · 0</summary><p id="pair"></p><div style="max-height:30vh;overflow:auto" id="entries"></div></details>
  <nav><button id="sendTab" aria-pressed="true">生成种子</button><button id="receiveTab" aria-pressed="false">导入种子</button><button id="diffTab" aria-pressed="false">差异预览</button></nav>  <div id="diffPane" hidden>
    <small>当前联盟 → 目标种子　·　仅在确认后修改</small>
    <strong id="targetName"></strong><details id="shareIncoming"><summary>收藏或分享目标种子</summary><p>分享完整目标，包含名称、说明和所有已读取规则，不受勾选影响。简介不含规则，请附上 JSON 或种子码。</p></details>
    <div id="diffTotals" role="status"></div>
    <div id="cross" hidden style="padding:10px;background:#20364b;border-radius:10px;margin:10px 0">
    <b>执行前检查</b><div id="crossInfo"></div><small id="crossNote" class="warn"></small>
    <button type="button" id="backupNow">备份当前配置</button> <button type="button" class="soft" id="exportCheck">导出检查报告</button>
    <details><summary>全部分类差异及处理方式</summary><div id="crossRows" style="max-height:24vh;overflow:auto"></div></details></div>
    <p id="scopeNote"></p>
    <div id="modeChanges"></div>
    <small class="warn" id="canFill"></small><footer><select id="diffType"  aria-label="差异类型"></select><select id="diffGroup" aria-label="差异分类"></select></footer>
    <button type="button" hidden id="batchOpen"></button><small id="diffCount"></small><div id="diffRows"></div>
  </div>

  <div hidden id="receive"><h3>选择目标种子</h3><p>导入后自动核对当前联盟。预览不会写入或提交。</p><div id="uploadSlot"></div><details id="shelf"><summary id="shelfLabel">我的种子库</summary><p>仅手动收藏。保存在当前浏览器的本站存储中，同一站点脚本可访问。清除站点数据会删除收藏，请另存 JSON。离线页与 ESPN 不共享收藏。</p><input type="search" id="shelfSearch" placeholder="搜索名称或说明"><small role="status" id="shelfStatus"></small><div id="shelfRows"></div></details><details><summary>粘贴种子码或 JSON</summary>
  <label>粘贴 JFFL1 种子码或 JSON<textarea id="paste" maxlength="1500000" placeholder="JFFL1.…" spellcheck="false"></textarea></label>
  <button id="parse">解析种子</button> <button class="soft" id="clear">清空</button></details>
  <label style="margin-top:12px">本地文件　JSON / TXT<input id="sourceFile" type="file" accept=".txt,.json"></label>
  <p role="status" id="message"></p>
  <div hidden id="received"><strong id="seedName"></strong><p id="seedDesc"></p><b id="totals"></b><p id="coverage"></p><small id="positions"></small>
  <details><summary>本地双文件核对 · 只读</summary><p>已导入种子作为目标。选择基准备份，不写入 ESPN。缺项不代表停用，比率相同也可能存在取整差异。</p><input id="baseLocal" type="file" accept=".txt,.json"><p role="status" id="fileSummary"></p><button type="button" hidden id="fileExport">导出只读报告</button><div id="positionPlan" style="max-height:42vh;overflow:auto"></div><div id="fileRows" style="max-height:40vh;overflow:auto"></div></details><button id="compareButton">与当前联盟比较 →</button><select id="categories" aria-label="导入规则分类"></select><div id="incoming"></div></div></div>
  <div id="send">
  <div id="summary" role="status"></div><p id="alert"></p><div id="locators"></div>
  <label>种子名称（选填）<input id="title" maxlength="60" placeholder="例如 JFFL Elite 2026"></label>
  <label>说明（选填，分享时可见）<input id="desc" maxlength="180" placeholder="例如 RB 单独计分"></label>
  <button type="button" id="make">生成并校验种子</button>
  <p id="status" role="status"></p>
  <div hidden id="output"><div id="shareMade"><b>分享当前种子</b><small>名称和说明会一并分享。请发送 JSON 或完整种子码，简介仅供阅读。</small></div><textarea readonly aria-label="种子字符串" id="token"></textarea>
  <button type="button" id="copy" hidden>复制种子</button><button class="soft" type="button" id="txt">下载 TXT</button><button class="soft" type="button" id="json" hidden>下载 JSON</button><small id="filename"></small></div>
  <p>只保存当前可见规则，含停用项。筛选不影响生成。仅本地处理，未上传。</p>
  <details id="preview"><summary>规则预览</summary><footer><select id="group" aria-label="分类"></select><select id="only" aria-label="筛选"><option value="">全部规则</option><option value="true">已启用</option><option value="false">已停用</option><option value="null">状态未知</option><option value="review">全部检查提示</option><option value="missing">未映射</option><option value="infer">推断分类</option></select></footer><small id="filtered"></small><div id="list"></div></details>
  <details id="advanced"><summary>高级检查 · 标准化 JSON</summary><p id="note"></p><label><input type="checkbox" id="tech"> 在规则预览中显示技术字段</label><textarea id="raw" readonly aria-label="标准化快照"></textarea></details>
  </div></section><div id="mark" hidden></div>`;
  const $=s=>ui.querySelector(s);
  $('#uploadSlot').append($('#sourceFile').parentElement);
  const nav=$('nav');
  $('header').after(nav);
  nav.append($('#receiveTab'),$('#diffTab'),$('#sendTab'));
  $('#sendTab').textContent='导出种子';
  $('#diffTab').textContent='核对与执行';
  $('#receiveTab').textContent='导入';
  $('#diffPane').after($('#batchReport'),$('#log'));
  $('#reviewBox').before($('#pendingSummary'));
  const quick=document.createElement('div');quick.id='quick';
  $('#batchList').before(quick);
  const totals=$('#diffTotals');
  new MutationObserver(()=>{
    if(totals.firstElementChild)return;
    const matches=[...totals.textContent.matchAll(/(首次差异|剩余差异|相同|需核对|位置模式冲突) (\d+)/g)];
    if(matches.length!==5)return;
    totals.textContent='';
    for(const [,label,num] of matches){
      const cell=document.createElement('span'),v=document.createElement('b');
      v.textContent=num;cell.append(v,label.replace('位置模式冲突','位置冲突'));totals.append(cell);
    }
  }).observe(totals,{childList:true});
function createSeedCodec(dictionary) {
  const catalog=new Map(dictionary.map(d=>[d.key,d]));
  const check=(ok,msg)=>{if(!ok)throw Error(msg)};
  const text=s=>typeof s==='string' && s.length>0 && s.length<=160;
  const count=n=>Number.isSafeInteger(n)&&n>=0;
  const scopes='ALL OTHER QB RB WR TE K LB DB DL CB DT DE S D/ST FLEX UNSPECIFIED'.split(' ');
  const limit=1024*1024;
  function normalize(x){
    check(x?.source==='ESPN'&&x.sport==='NFL'&&x.dictionaryVersion==='0.2.1','来源或字典版本不支持');
    const snapshot=x.format==='JFFL-Scoring'&&x.schemaVersion===1;
    check(snapshot||(x.format==='JFFL-Seed'&&x.version===1),'格式或版本不支持');
    check(x.coverage==='partial'&&count(x.hidden)&&count(x.folds),'缺少覆盖范围');
    check(Array.isArray(x.rules)&&x.rules.length>0&&x.rules.length<=3000,'规则数量异常');
    check(Array.isArray(x.modes)&&x.modes.length<=100,'位置模式异常');
    const modes=x.modes.map(({group,value})=>{
      check(text(group)&&text(value),'无效位置设置');return {group,value};
    });
    const seen=new Set();
    const rules=x.rules.map((r,i)=>{
      const {key,scope,enabled,points,unit,per,condition,options}=r;
      const d=catalog.get(key),id=key+'@'+scope;
      check(d&&r.group===d.group&&r.code===d.code&&r.subject===key.split('.')[0],'第 '+(i+1)+' 行未映射或分类异常');
      check(scopes.includes(scope)&&!seen.has(id),id+' 位置不明或重复');seen.add(id);
      check(typeof enabled==='boolean'&&Number.isFinite(points),id+' 状态或分值不明');
      check(unit===d.unit&&Number.isFinite(per)&&per>0,id+' 单位异常');
      check(Array.isArray(options)&&options.length<=32&&options.every(text),id+' 选项异常');
      const nums=options.filter(s=>Number.isFinite(Number(s)));
      check(nums.length<=1&&(!nums.length||Number(nums[0])===per),id+' 计量冲突');
      const c=d.condition;
      check(c===null?condition===null:condition&&Object.keys(condition).length===4&&Object.keys(c).every(k=>condition[k]===c[k]),id+' 触发条件与字典不符');
      return {key,group:d.group,code:d.code,subject:r.subject,scope,enabled,points,unit,per,condition:c?{...c}:null,options:[...options]};
    });
    let meta;
    if(x.meta!==undefined){
      check(x.meta&&typeof x.meta.name==='string'&&x.meta.name.length<=60&&typeof x.meta.description==='string'&&x.meta.description.length<=180,'名称或说明无效');
      meta={name:x.meta.name,description:x.meta.description};
    }
    return {...(meta?{meta}:{}),format:'JFFL-Seed',version:1,dictionaryVersion:'0.2.1',source:'ESPN',sport:'NFL',coverage:'partial',hidden:x.hidden,folds:x.folds,modes,rules};
  }
  function crc(a){
    let n=-1;
    for(const b of a){n^=b;for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0);}
    return ((~n)>>>0).toString(16).padStart(8,'0');
  }
  async function transform(bytes,stream){
    const reader=new Blob([bytes]).stream().pipeThrough(stream).getReader();
    const chunks=[];let size=0;
    while(true){
      const {done,value}=await reader.read();if(done)break;
      size+=value.length;
      if(size>limit){await reader.cancel();throw Error('内容超过 1 MiB');}
      chunks.push(value);
    }
    return new Uint8Array(await new Blob(chunks).arrayBuffer());
  }
  function base64(a){
    let s='';for(let i=0;i<a.length;i+=8192)s+=String.fromCharCode(...a.subarray(i,i+8192));
    return btoa(s).split('+').join('-').split('/').join('_').replace(/=+$/,'');
  }
  async function encode(x){
    const raw=new TextEncoder().encode(JSON.stringify(normalize(x)));
    check(raw.length<=limit,'种子过大');
    const bytes=await transform(raw,new CompressionStream('gzip'));
    return 'JFFL1.'+base64(bytes)+'.'+crc(bytes);
  }
  async function decode(s){
    check(typeof s==='string'&&s.length<1500000,'无效种子长度');
    const parts=s.trim().split('.');
    check(parts.length===3&&parts[0]==='JFFL1'&&/^[a-zA-Z0-9_-]+$/.test(parts[1]),'种子格式或版本错误');
    const bytes=Uint8Array.from(atob(parts[1].split('-').join('+').split('_').join('/')),v=>v.charCodeAt(0));
    check(bytes.length<=limit&&crc(bytes)===parts[2]&&base64(bytes)===parts[1],'校验失败，请重新复制');
    const raw=await transform(bytes,new DecompressionStream('gzip'));
    const x=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
    check(x.format==='JFFL-Seed','无效载荷');
    return normalize(x);
  }
  return {normalize,encode,decode};
}
  function foldCandidates(area){
    const root=area===document.body?(all(area,'main,[role=main],form').find(e=>/categories selected|same for all positions|passing yards/i.test(text(e)))||area):area;
    return all(root,'details:not([open]),[aria-expanded=false]').filter(el=>{
      if(el.closest(exclude+', [role=banner], [aria-label*="search" i], [data-testid*="search" i]'))return false;
      const title=tidy(el.getAttribute('aria-label')||text(el.querySelector('summary')||el));
      if(!category.test(title)&&!/categories selected|head coach|team defense|scoring|punt|defense|team management/i.test(title)&&!el.closest('[class*="scoring" i],[id*="scoring" i]'))return false;
      if(!visible(el)||el.matches('select,input,[role=combobox],[role=listbox],[role=menuitem],[aria-haspopup]:not([aria-haspopup=false])')||el.closest('[role=combobox],[role=listbox],[role=menu]'))return false;
      const target=document.getElementById(el.getAttribute('aria-controls')||'');
      return !target||!target.matches('[role=listbox],[role=menu],[role=tree]');
    }).filter(el=>!el.parentElement?.closest('details:not([open])'));
  }
  let locatorTimer;
  function locateFold(el){
    if(!el.isConnected||!visible(el)){run();return;}
    const mark=$('#mark');
    clearTimeout(locatorTimer);
    el.scrollIntoView({block:'center',behavior:'auto'});
    $('section').hidden=true;$('#open').hidden=false;
    const pos=el.getBoundingClientRect();
    Object.assign(mark.style,{top:pos.top+'px',left:pos.left+'px',width:pos.width+'px',height:pos.height+'px'});
    mark.hidden=false;
    locatorTimer=setTimeout(()=>{mark.hidden=true;
      if(host.isConnected&&el.isConnected&&$('#open').hidden===false)run();
    },2200);
  }
  function diagnostics(area,rows,hidden,folds){
    const nodes=foldCandidates(area),box=$('#locators');box.textContent='';
    for(const [i,node] of nodes.entries()){
      const btn=document.createElement('button');btn.className='soft';btn.type='button';
      btn.textContent='定位 '+(i+1)+' · '+(node.getAttribute('aria-label')||text(node)||'未命名控件').slice(0,32);
      btn.onclick=()=>locateFold(node);box.append(btn);
    }
    const seen=new Set(),errors=[],warnings=[],info=[];
    for(const r of rows){
      const id=r.key+'@'+r.scope;
      if(!r.key||seen.has(id)||r.scope==='UNKNOWN'||typeof r.enabled!=='boolean'||!Number.isFinite(r.points)||!r.per||r.issues.includes('计量需核对'))errors.push(r);
      else if(r.issues.length){
        if(!r.enabled&&r.issues.every(i=>i==='奖励叠加待确认'))info.push(r);
        else warnings.push(r);
      }
      seen.add(id);
    }
    $('#make').disabled=!!errors.length||!rows.length;
    $('#alert').textContent=[!rows.length?'未读取到规则':errors.length?'错误 '+errors.length+' 项，暂停生成':'',warnings.length?'需核对 '+warnings.length+' 项':'',folds?'疑似折叠 '+folds+' 处':'',hidden?'隐藏 '+hidden+' 行':'',info.length?'提示 '+info.length+' 项停用奖励':''].filter(Boolean).join(' · ')||'可见规则检查通过';
    $('#preview summary').textContent='规则预览 · '+[errors.length?'错误 '+errors.length+' 项':'',warnings.length+' 项需核对',info.length+' 项提示'].filter(Boolean).join(' · ');
  }
  function fileBase(){
    const safe=tidy($('#title').value).replace(/[<>:"/\\|?*\x00-\x1f\s]+/g,'-').replace(/^[. -]+|[. -]+$/g,'');
    return (safe?/^JFFL(-|$)/i.test(safe)?safe:'JFFL-'+safe:'JFFL-Scoring')+'.seed.';
  }
function createImporter(codec,dictionary){
  const groups=new Set(dictionary.map(d=>d.group));
  function validate(seed){
    const modes=new Map(), scopes=new Map();
    for(const m of seed.modes){
      if(!groups.has(m.group)||modes.has(m.group))throw Error('位置模式重复或分类未知');
      modes.set(m.group,m.value);
    }
    for(const r of seed.rules){
      const set=scopes.get(r.key)||new Set();
      set.add(r.scope);scopes.set(r.key,set);
      if((set.size>1&&(set.has('ALL')||set.has('UNSPECIFIED')))||
        (/same for all positions/i.test(modes.get(r.group)||'')&&r.scope!=='ALL'))
        throw Error(r.key+' 的位置与分组模式冲突');
    }
    return seed;
  }
  async function parse(input,kind){
    if(typeof input!=='string'||input.length>1500000)throw Error('内容过长');
    const s=input.trim();
    if(!s)throw Error('请输入种子或选择文件');
    try{
      if(kind==='json'){
        let obj;
        try{obj=JSON.parse(s);}catch{throw Error('JSON 格式错误，请使用完整的种子文件');}
        if(obj?.format!=='JFFL-Seed'||obj.version!==1)throw Error('仅支持 JFFL-Seed V1，请勿导入检查快照');
        return validate(codec.normalize(obj));
      }
      return validate(await codec.decode(s));
    }catch(e){
      throw Error(/[\u4e00-\u9fff]/.test(e.message)?e.message:'内容损坏或字段类型不正确，请重新导出');
    }
  }
  async function readFile(file){
    if(!file||!/[.](txt|json)$/i.test(file.name))throw Error('请选择 TXT 或 JSON 文件');
    if(file.size>1500000)throw Error('文件过大，最大 1.5 MB');
    let text;
    try{text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer());}
    catch{throw Error('文件无法读取，请使用 UTF-8 编码');}
    return parse(text,/\.json$/i.test(file.name)?'json':'txt');
  }
  return {parse,readFile};
}
  const codec=createSeedCodec(dictionary);
  const importer=createImporter(codec,dictionary);
  let currentSnapshot=null,importedSeed=null,requestId=0;
// Always compare from the current page (left) to the imported seed (right).
function compareScoring(left,right){
  const entries=[],modes=[];
  const index=x=>{
    const map=new Map();
    for(const r of x.rules){
      const id=JSON.stringify([r.key,r.scope]);
      if(!map.has(id))map.set(id,[]);
      map.get(id).push(r);
    }
    return map;
  };
  const a=index(left),b=index(right);
  const bad=r=>!r.key||!r.scope||r.scope==='UNKNOWN'||!Number.isFinite(r.points)||
    typeof r.enabled!=='boolean'||!Number.isFinite(r.per)||r.per<=0||r.unit==='unknown'||
    (r.issues||[]).some(i=>/未映射|重复身份|计量需核对|未核实隐藏|分类推断|附加选项/.test(i));
  const bounds=c=>c?[c.metric,c.period,c.min,c.max]:null;
  const equal=(x,y)=>JSON.stringify(x)===JSON.stringify(y);
  for(const id of new Set([...a.keys(),...b.keys()])){
    const x=a.get(id)||[],y=b.get(id)||[],l=x[0],r=y[0],ref=l||r;
    let type='相同';const changes=[];
    if(x.length>1||y.length>1||[...x,...y].some(bad)){
      type='需核对';changes.push(x.length>1||y.length>1?'重复身份':'读取不确定');
    }else if(l&&r&&l.scope==='OTHER'&&(()=>{
      const scopeSet=(s,byKey)=>[...new Set(s.rules.filter(z=>z.group===l.group&&(!byKey||z.key===l.key)).map(z=>z.scope))].sort().join(',');
      return [true,false].some(k=>scopeSet(left,k)!==scopeSet(right,k));
    })()){
      type='需核对';changes.push('OTHER 覆盖范围不同');
    }else if(!l||!r){
      type=l?'仅当前':'仅种子';changes.push('另一侧未读取，不能推断启停');
    }else{
      if(l.enabled!==r.enabled)changes.push(r.enabled?'启用':'停用');
      if(l.points!==r.points)changes.push('分值');
      if(l.unit!==r.unit||l.per!==r.per)changes.push('计量');
      if(!equal(bounds(l.condition),bounds(r.condition)))changes.push('条件');
      if(!equal(l.options,r.options))changes.push('选项');
      if(changes.length)type=l.enabled!==r.enabled?changes[0]:r.enabled?'修改':'停用项调整';
    }
    entries.push({type,changes,group:ref.group,key:ref.key,scope:ref.scope,left:l,right:r});
  }
  for(const group of new Set([...left.modes,...right.modes].map(m=>m.group))){
    const pick=s=>s.modes.filter(m=>m.group===group).map(m=>m.value).sort();
    const l=pick(left),r=pick(right);
    if(!equal(l,r)||l.length>1||r.length>1)modes.push({group,left:l,right:r});
  }
  const count=t=>entries.filter(e=>e.type===t).length;
  const changed=['启用','停用','修改','停用项调整'].reduce((n,t)=>n+count(t),0);
  return {entries,modes,changed,same:count('相同'),review:entries.length-changed-count('相同')};
}
  // References are local to a scan. Never serialize DOM nodes into seeds.
  const boxesByRule=new WeakMap();
  const fieldsByRule=new WeakMap();
  let extraControls=0,busy=false,historyURL='',undoLog=[],previewURL='';
  const noteEdit=msg=>{$('#editStatus').textContent=msg;if(!batch&&/失败|待核验|未确认/.test(msg))problem(msg);};
  function refreshUndo(){
    if(historyURL!==location.href){stopManual();records=[];drawLog();undoLog=[];batches.length=0;$('#elapsed').textContent='';$('#batchProgress').textContent='';historyURL=location.href;noteEdit('');}
    if(!batch)showHistory();
    const last=undoLog[undoLog.length-1];
    $('#undo').hidden=!last;
    $('#undo').disabled=busy;
    if(last)$('#undo').textContent=last.unitEdit?'撤销计量 · '+last.key+' / '+last.scope+' → 每 '+last.from:last.toggle?'撤销上次开关 · '+last.key+' / '+last.scope+' → '+toggleLabel(last.from):'撤销上次填入 · '+last.key+' / '+last.scope+' → '+last.from;
  }
  function liveInput(r){
    const f=fieldsByRule.get(r);
    return f instanceof HTMLInputElement&&['number','text'].includes(f.type)&&f.isConnected&&visible(f)&&
      !f.matches(':disabled,[readonly],[aria-disabled=true],[aria-readonly=true]')&&
      !f.closest('[inert],[aria-disabled=true]')&&f.value.trim()!==''&&Number(f.value)===r.points?f:null;
  }
  function fixedMatch(e){
    const a=e.left,b=e.right;
    return a?.scope==='UNSPECIFIED'&&b?.scope===a.scope&&b.enabled&&Number.isFinite(b.points)&&b.points!==0&&
      ['Kicking','D/ST','Miscellaneous','Defensive Players'].includes(a.group)&&a.group===b.group&&
      a.key===b.key&&a.code===b.code&&a.unit===b.unit&&a.per===b.per&&
      JSON.stringify(a.condition)===JSON.stringify(b.condition)&&JSON.stringify(a.options)===JSON.stringify(b.options)&&
      !currentSnapshot.modes.some(m=>m.group===a.group)&&!importedSeed.modes.some(m=>m.group===a.group)&&
      !importedSeed.hidden&&!importedSeed.folds&&currentSnapshot.rules.filter(x=>x.key===a.key).length===1&&
      importedSeed.rules.filter(x=>x.key===a.key).length===1;
  }
  function fixedEnable(e){
    return e.type==='启用'&&e.left?.enabled===false&&e.left.points===0&&fixedMatch(e);
  }
  function optIn(e){
    return e.scope==='UNSPECIFIED'&&(e.type==='启用'||e.group==='Defensive Players');
  }
  function fixedScore(e){
    if(e.left?.enabled&&e.group==='Defensive Players')return fixedMatch(e);
    const a=e.left,b=e.right;
    return a?.scope==='UNSPECIFIED'&&b?.scope===a.scope&&a.enabled&&b.enabled&&
      ['Kicking','D/ST','Miscellaneous'].includes(a.group)&&a.group===b.group&&
      a.key===b.key&&a.unit===b.unit&&a.per===b.per&&
      JSON.stringify(a.condition)===JSON.stringify(b.condition)&&JSON.stringify(a.options)===JSON.stringify(b.options)&&
      !currentSnapshot.modes.some(m=>m.group===a.group)&&!importedSeed.modes.some(m=>m.group===a.group)&&
      currentSnapshot.rules.filter(x=>x.key===a.key).length===1&&importedSeed.rules.filter(x=>x.key===a.key).length===1;
  }
  function reason(e,modes){
    if(e.type!=='修改'||!e.left?.enabled||!e.right?.enabled||e.changes.join()!=='分值')return '仅支持双方启用且只改分值';
    if(modes.some(m=>m.group===e.group)||!(positionOK(e.left,currentSnapshot.modes)||fixedScore(e)))return '位置模式不一致或未确认';
    if(e.left.locked||e.left.issues.length||e.left.via!=='section')return '控件锁定或该项需核对';
    if(currentSnapshot.hidden||currentSnapshot.folds||extraControls)return '当前页面存在隐藏、折叠或额外控件';
    if(!liveInput(e.left))return '未找到可编辑的单一分值框';
    return '';
  }
  function locateLive(job,expected,undo=false){
    if(job.url!==location.href)throw Error('页面已切换');
    const root=locate();if(!root)throw Error('计分区域不可见');
    const scanNow=scan(root);
    const matches=scanNow.results.filter(x=>x.key===job.key&&x.scope===job.scope);
    if(matches.length!==1)throw Error('项目缺失或重复');
    const r=matches[0],f=liveInput(r);
    if(!f||r.locked||r.issues.length||!r.enabled||r.via!=='section'||(expected!==undefined&&r.points!==expected))throw Error('字段已变化或不可编辑');
    if(JSON.stringify([r.group,r.unit,r.per,r.condition,r.options,scanNow.modes.filter(m=>m.group===r.group)])!==job.signature)
      throw Error('单位、条件或位置已变化');
    if(!undo&&(scanNow.hidden||scanNow.folds||scanNow.extraMenus.length))throw Error('请先展开并核对所有计分控件');
    return f;
  }

  function assign(f,value,guard,begin){
    const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
    const event=(name,cancelable)=>new InputEvent(name,{bubbles:true,composed:true,cancelable,inputType:'insertReplacementText',data:value});
    if(!document.hasFocus()||document.hidden)throw Error('请将 ESPN 标签页置于前台后重试');
    if(document.activeElement===f)f.blur();
    f.focus({preventScroll:true});
    try{
      if(!document.hasFocus()||document.activeElement!==f)throw Error('目标框无法聚焦');
      guard();
      if(!f.dispatchEvent(event('beforeinput',true)))throw Error('页面取消输入');
      if(!document.hasFocus()||document.activeElement!==f)throw Error('输入焦点已变化');
      guard();begin();setter.call(f,value);
      f.dispatchEvent(event('input',false));
      if(f.isConnected&&f.value===value)f.dispatchEvent(new Event('change',{bubbles:true}));
    }finally{if(document.activeElement===f)f.blur();}
  }
  function inspectScore(input,value,expected){
    const v=input.validity;
    const problems=[];
    const implicit=input.type==='number'&&!input.hasAttribute('step')&&v.stepMismatch;
    if(!value.trim()||!Number.isFinite(expected)||Number(value)!==expected||input.value!==value)problems.push('数值未被完整保留');
    for(const flag of ['rangeUnderflow','rangeOverflow','patternMismatch','tooLong','tooShort','typeMismatch','badInput','valueMissing','customError']){
      if(v[flag])problems.push(flag);
    }
    if(v.stepMismatch&&!implicit)problems.push('stepMismatch（指定步长不匹配）');
    if(input.type==='text'&&input.maxLength>=0&&value.length>input.maxLength)problems.push('超过最大长度');
    if(input.type==='text'&&input.minLength>value.length)problems.push('小于最小长度');
    if(!v.valid&&!implicit&&!problems.length)problems.push('浏览器判定无效');
    const attrs=['type','step','min','max','pattern','maxlength','minlength'].map(k=>k+'='+(input.getAttribute(k)??'未设')).join(' · ');
    return {implicit,problems,attrs};
  }
  function preflight(f,value,to){
    const probe=f.cloneNode(false);probe.value=value;
    const result=inspectScore(probe,value,to);
    if(f.validity.customError)result.problems.push('原页面自定义校验未通过');
    if(result.problems.length)throw Error(result.problems.join('、')+' ｜ '+result.attrs);
    return result;
  }
  let baseline=null,records=[],armed=null;

  function traceInput(f){
    const events=[],types=['focus','beforeinput','input','change','blur','focusout'];
    const record=e=>{if(events.length<48)events.push(e.type+(e.isTrusted?'':'*'));};
    for(const k of types)f.addEventListener(k,record,true);
    return {events,stop(){for(const k of types)f.removeEventListener(k,record,true);}};
  }
  function others(job){
    const root=locate();
    if(!root)throw Error('无法核对计分区');
    const snapshot=scan(root);
    return JSON.stringify([snapshot.modes,snapshot.results.filter(r=>r.key!==job.key||r.scope!==job.scope)
      .map(r=>JSON.stringify([r.key,r.scope,r.enabled,r.points,r.per,r.options])).sort()]);
  }
  function diagnostic(f){
    const attr=k=>f.getAttribute(k)??'未设';
    return 'value='+f.value+' · HTML value='+attr('value')+' · defaultValue='+f.defaultValue+
      ' · min='+attr('min')+' · max='+attr('max')+' · step='+attr('step')+
      ' · 焦点='+(document.activeElement===f?'是':'否')+' · stepMismatch='+f.validity.stepMismatch+
      ' · valid='+f.validity.valid+(f.validationMessage?' · '+f.validationMessage:'');
  }
  function stopManual(){
    if(armed){armed.cleanup();armed=null;$('section').style.maxHeight='';}
    $('#stopManual').hidden=true;
  }
  function drawLog(){
    const box=$('#entries');box.textContent='';
    $('#logTitle').textContent='本页操作记录与诊断 · '+records.length;
    const latest=new Map();
    for(const r of records){
      if(!latest.has(r.key))latest.set(r.key,r);
      const item=addText(box,'article','');
      addText(item,'b',r.kind+' · '+r.key+' · '+r.from+' → '+r.to);
      addText(item,'div',r.status,r.status.includes('核验')||r.status.includes('失败')?'warn':'desired');
      for(const s of r.samples)addText(item,'small',s.time+' · '+s.text);
      if(r.events)addText(item,'small','事件 · '+r.events.join(' → ')+' （* 为脚本派发）');
      if(r.before)addText(item,'small','操作前 · '+r.before);
      if(r.detail)addText(item,'small',r.detail);
    }
    const auto=records.find(r=>r.kind==='脚本填入'&&r.samples.length===3);
    const hand=auto&&records.find(r=>r.kind==='手动输入'&&r.key===auto.key&&r.to===auto.to&&r.from===auto.from&&r.samples.length===3);
    let message='对照同一条规则的相同起点与目标值。手动测试时请在输入后点击空白处。';
    if(hand){
      const a=auto.samples[2],b=hand.samples[2];
      message=auto.key+' · '+auto.from+' → '+auto.to+' ｜ '+(!a.ok||!b.ok?'至少一次未稳定回读，需核对':a.step&&b.step?'两种方式均出现步长冲突，不能据此确认 ESPN 保存结果。':a.valid&&b.valid?'两种方式的最终浏览器校验均通过，尚未验证保存。':a.step&&b.valid?'手动通过，脚本仍有步长冲突，请比较 HTML value 与 defaultValue。':'两次结果不同，请核对事件与属性。');
    }
    $('#pair').textContent=message;
    $('#pendingSummary').textContent='本页最近状态 · 待核验 '+[...latest.values()].filter(r=>r.status.includes('核验')).length+' · 失败 '+[...latest.values()].filter(r=>r.status.includes('失败')).length;
    $('#pendingSummary').hidden=!records.length;
    const issue=[...latest.values()].some(x=>/失败|待核验/.test(x.status));
    $('#pendingSummary').classList.toggle('good',!issue);
    if(issue)$('#log').open=true;
  }
  function centRisk(v){
    return Number.isFinite(v)&&Number(v.toFixed(2))===v&&Math.trunc(v*100)/100!==v;
  }
  function capture(job,expected,time,element){
    try{
      const f=element||locateLive(job,undefined,true);
      const v=f.validity,step=v.stepMismatch,valid=v.valid;
      const ok=f.isConnected&&f.value.trim()!==''&&Number(f.value)===expected;
      return {time,ok,step,valid,actual:f.value.trim()!==''&&Number.isFinite(Number(f.value))?Number(f.value):null,text:diagnostic(f)};
    }catch(e){return {time,ok:false,text:'无法回读 · '+e.message};}
  }
  async function observe(job,kind,from,to,f,trace,before,baselineOthers){
    const rec={events:trace?.events,before,key:job.key+' / '+job.scope,from,to,kind,status:'已输入 · 等待回读',samples:[],detail:''};
    records.unshift(rec);records.length=Math.min(50,records.length);
    rec.samples.push(capture(job,to,kind==='手动输入'?'失焦时':'写入后',f));drawLog();
    for(const [delay,label] of [[550,'约 0.55 秒'],[2450,'约 3 秒']]){
      await new Promise(resolve=>setTimeout(resolve,delay));
      if(job.url!==location.href||!records.includes(rec))throw Error('已离开测试页面');
      rec.samples.push(capture(job,to,label));
    }
    const end=rec.samples[2];
    rec.status=!end.ok?'失败 · 数值回弹、被更改或无法回读':!end.valid||!rec.samples[1].ok?'待核验 · '+(end.step?'默认步长冲突':'校验异常或数值波动'):kind==='撤销'?'已撤销 · 页面校验通过':'已填入 · 页面校验通过';
    if(baselineOthers!==undefined){
      try{rec.unchanged=others(job)===baselineOthers;}catch{rec.unchanged=false;}
      rec.detail=rec.unchanged?'其余可见规则未变化':'其他规则或页面结构有变化，请检查';
      if(!rec.unchanged&&end.ok)rec.status='待核验 · '+rec.detail;
    }
    drawLog();return rec;
  }
  function armManual(job){
    if(busy)return;
    dismiss();stopManual();
    try{
      const f=locateLive(job,job.from,false);
      const baselineOthers=others(job),before=diagnostic(f),trace=traceInput(f);
      let edited=false;
      const change=e=>{if(e.isTrusted)edited=true;};
      const leave=async()=>{
        if(!edited||busy)return;
        stopManual();busy=true;refreshUndo();
        const target=f.value.trim()!==''&&Number.isFinite(Number(f.value))?Number(f.value):job.to;
        noteEdit('手动输入已失焦，正在回读。请等待约 3 秒。');
        try{
          const rec=await observe(job,'手动输入',job.from,target,f,trace,before,baselineOthers);
          if(job.url===location.href)noteEdit('手动输入 · '+rec.status+'。手动修改需自行恢复。');
        }catch(e){if(job.url===location.href)noteEdit(e.message);}
        finally{busy=false;refreshUndo();if(job.url===location.href&&!$('section').hidden)run();}
      };
      f.addEventListener('input',change);f.addEventListener('blur',leave);
      armed={cleanup(){setTimeout(()=>trace.stop(),0);f.removeEventListener('input',change);f.removeEventListener('blur',leave);}};
      $('#stopManual').hidden=false;
      noteEdit('手动诊断 '+job.key+' · 请在 ESPN 输入 '+job.to+'，点击空白处并等待 3 秒。面板不会代填。');
      const panel=$('section');
      panel.style.maxHeight='30vh';panel.scrollTop=0;
      f.scrollIntoView({block:'center'});f.focus();
    }catch(e){noteEdit(e.message);}
  }
  $('#stopManual').onclick=()=>{stopManual();noteEdit('已停止监听，未恢复手动输入。');};
  function commitUndo(j){
    if(undoLog[undoLog.length-1]!==j)throw Error('撤销顺序变化');
    if(typeof batch==='undefined'||!batch?.reversing)undoLog.pop();
  }
  let pending=null;
  function dismiss(){
    pending=null;quick.textContent='';$('#batchList').textContent='';$('#batchList').hidden=true;$('#acceptEdit').disabled=false;$('#reviewBox').hidden=true;
  }
  function reviewScore(job,undo){
    if(busy||job.url!==location.href)return;
    dismiss();stopManual();
    const from=undo?job.to:job.from,to=undo?job.from:job.to;
    try{
      const f=locateLive(job,from,undo);
      const check=preflight(f,undo?job.original:String(to),to);
      pending={job,undo,implicit:check.implicit};
      $('#reviewTitle').textContent=(undo?'撤销':'填入')+' · '+job.group+' / '+job.key+' · '+job.scope;
      $('#reviewValue').textContent=from+' → '+to+' 分';
      $('#reviewRisk').textContent=(check.implicit?'浏览器默认步长与小数不匹配，页面可能拒绝保存。':'')+'仅限测试联盟。脚本不提交，页面可能自动保存。';
      $('#acceptEdit').textContent=undo?'确认撤销':check.implicit?'确认试填':'确认填入';
      $('#reviewBox').hidden=false;
      $('section').scrollTop=0;$('#cancelEdit').focus();
    }catch(e){noteEdit('未改动 · '+e.message);}
  }
  $('#cancelEdit').onclick=()=>{dismiss();noteEdit('已取消，本次未改动。');};
  $('#acceptEdit').onclick=()=>{
    const op=pending;dismiss();
    if(op?.rollback)return rollbackBatch(op.rollback,op.n);
    if(op?.batch)return executeBatch(op);
    if(op?.chain)return applyChain(op);
    if(op?.unitEdit)return applyUnit(op.job,op.undo);
    if(op?.toggle)return applyToggle(op.job,op.undo);
    if(op)applyScore(op.job,op.undo,op.implicit);
  };
  async function applyScore(job,undo,approvedImplicit){
    if(busy||job.url!==location.href)return;
    const from=undo?job.to:job.from,to=undo?job.from:job.to;
    busy=true;refreshUndo();
    let attempted=false,msg='';
    try{
      const f=locateLive(job,from,undo);
      const value=undo?job.original:String(to);
      const result=preflight(f,value,to);
      if(result.implicit!==approvedImplicit)throw Error('页面步长限制已变化，请重新核对');
      const baselineOthers=others(job),before=diagnostic(f),trace=traceInput(f);
      const guard=()=>{
        if(locateLive(job,from,undo)!==f||preflight(f,value,to).implicit!==approvedImplicit)throw Error('聚焦后控件或限制变化');
      };
      try{
        assign(f,value,guard,()=>{
          if(!undo){job.original=f.value;undoLog.push(job);}
          attempted=true;
        });
      }finally{trace.stop();}
      noteEdit('已执行输入，正在检查是否回弹，请等待约 3 秒。');
      const rec=await observe(job,undo?'撤销':'脚本填入',from,to,f,trace,before,baselineOthers);
      if(!rec.samples[2].ok){
        const [first,mid,end]=rec.samples,actual=end.actual;
        const stable=first.ok&&mid.valid&&end.valid&&Number.isFinite(actual)&&mid.actual===actual;
        if(stable){
          rec.status='失败 · 目标 '+to+' 分，页面稳定回读 '+actual+' 分';
          if(actual===from)rec.status+='，已回到操作前数值';
        }
        if(batch?.info)batch.info.valueMismatch={key:job.key,scope:job.scope,original:from,requested:to,actual,stable,samples:rec.samples};
        if(!undo&&stable&&actual!==from&&rec.unchanged&&undoLog[undoLog.length-1]===job&&
           Math.abs(Math.abs(to-actual)-0.01)<1e-10&&locateLive(job,actual,true)===f){
          job.requested=to;job.to=actual;
          rec.status+='。已停止，可确认撤销至 '+from+' 分';
          if(batch?.history){
            recordStep({...rec,kind:'偏差恢复点',requested:to,to:actual});
            batch.info.valueMismatch.recoverable=true;
          }
        }
        drawLog();throw Error(rec.status);
      }
      const after=locateLive(job,to,true);
      const live=inspectScore(after,after.value,to);
      if(!rec.samples[1].ok&&!live.implicit)msg='中途数值波动，请展开记录核验。';
      if(live.problems.length)throw Error(live.problems.join('、')+' ｜ '+live.attrs);
      if(rec.unchanged===false||!rec.samples[1].ok){msg='数值或其他可见规则有变化，需核对。请勿提交。';return;}
      if(undo&&!live.implicit&&rec.samples[2].valid!==false)commitUndo(job);
      msg+=(undo?'已撤销':'已填入')+' '+job.key+' · '+from+' → '+to+(live.implicit?'，已读到目标值，但默认步长校验仍未通过。请勿提交，建议撤销。':'，页面回读通过。脚本未提交。');
    }catch(err){
      if(attempted&&!undo){
        try{locateLive(job,from,true);undoLog.pop();}catch{}
      }
      msg=(attempted?'未确认填入结果，请核对原页 · ':'未改动 · ')+err.message;
    }finally{
      busy=false;refreshUndo();
      if(job.url===location.href){
        if(!$('section').hidden)run();
        noteEdit(msg);
      }
    }
  }
  $('#undo').onclick=()=>{const j=undoLog[undoLog.length-1];if(j?.unitEdit)reviewUnit(j,true);else if(j?.toggle)reviewToggle(j,true);else if(j)reviewScore(j,true);};
  const unitBoxes=new WeakMap(),positionBoxes=new WeakMap();
  function positionOK(r,modes){
    if(!r||['UNKNOWN','UNSPECIFIED'].includes(r.scope))return false;
    const m=modes.filter(x=>x.group===r.group);
    if(m.length!==1)return false;
    return r.scope==='ALL'?scopeOf(m[0].value)==='ALL':modeRe.test(m[0].value)&&!scopeOf(m[0].value);
  }
  function unitOption(r,target){
    const el=unitBoxes.get(r);
    if(!el||!el.isConnected||!visible(el)||el.multiple||el.matches(':disabled,[aria-disabled=true]')||el.closest('[inert],[aria-disabled=true]'))return null;
    const matches=Array.from(el.options).filter(o=>!o.matches(':disabled')&&Number(tidy(o.textContent))===target);
    return matches.length===1?{el,index:matches[0].index}:null;
  }
  function unitJob(e){
    const a=e.left,b=e.right;
    if(!a||!b||e.type!=='修改'||!a.enabled||!b.enabled||a.per===b.per||a.unit!==b.unit||
      !e.changes.includes('计量')||e.changes.some(c=>!['分值','计量','选项'].includes(c))||
      !positionOK(a,currentSnapshot.modes)||report.modes.some(m=>m.group===a.group)||
      a.issues.length||a.locked||a.via!=='section'||currentSnapshot.hidden||currentSnapshot.folds||extraControls||
      ![a,b].every(x=>x.options.length===1&&Number(x.options[0])===x.per)||!unitOption(a,b.per)||!unitOption(a,a.per))return null;
    return {unitEdit:true,key:a.key,scope:a.scope,group:a.group,unit:a.unit,from:a.per,to:b.per,points:a.points,target:b.points,url:previewURL,
      signature:JSON.stringify([a.condition,currentSnapshot.modes.filter(m=>m.group===a.group)])};
  }
  function readUnit(j,checkWrite=true){
    const root=locate();if(j.url!==location.href||!root)throw Error('页面已切换');
    const s=scan(root),rows=s.results.filter(r=>r.key===j.key&&r.scope===j.scope);
    const r=rows[0];
    if(rows.length!==1)throw Error(rows.length?'计量行重复':'未识别原计量行，请检查页面项目名称');
    if(!r.enabled||r.via!=='section'||r.unit!==j.unit||!positionOK(r,s.modes)||
      JSON.stringify([r.condition,s.modes.filter(m=>m.group===r.group)])!==j.signature)throw Error('原行的启用状态、计分单位、位置或条件已变化');
    if(checkWrite&&(r.locked||r.issues.length||s.hidden||s.folds||s.extraMenus.length))throw Error('当前控件不可写或需核对');
    if(!checkWrite&&r.issues.some(i=>i!=='页面编号需复核'))throw Error(r.issues.join('、'));
    return r;
  }
  function unitCheck(j,undo){
    const r=readUnit(j),opt=unitOption(r,undo?j.from:j.to);
    if(!opt||r.per!==(undo?j.to:j.from)||r.points!==(undo?j.after:j.points))throw Error('计量或分值变化，请重新读取');
    return opt;
  }
  function reviewUnit(job,undo){
    if(busy)return;
    dismiss();stopManual();
    try{
      unitCheck(job,undo);pending={job,undo,unitEdit:true};
      $('#reviewTitle').textContent=(undo?'撤销':'更改')+'计量 · '+job.key+' / '+job.scope;
      $('#reviewValue').textContent='每 '+(undo?job.to:job.from)+' → 每 '+(undo?job.from:job.to)+' '+job.unit;
      $('#reviewRisk').textContent='调整 Every 时 ESPN 可能联动分值。撤销时会按需补回原分值，仅限测试联盟。';
      $('#acceptEdit').textContent=undo?'确认撤销':'确认更改计量';
      $('#reviewBox').hidden=false;$('section').scrollTop=0;$('#cancelEdit').focus();
    }catch(err){noteEdit('未改动 · '+err.message);}
  }
  async function applyUnit(j,undo){
    if(busy)return;
    let rec,msg;busy=true;refreshUndo();
    try{
      if(undo&&undoLog[undoLog.length-1]!==j)throw Error('撤销顺序变化');
      const from=undo?j.to:j.from,to=undo?j.from:j.to;
      const base=others(j),{el,index}=unitCheck(j,undo);
      el.focus({preventScroll:true});
      try{
        const live=unitCheck(j,undo);
        if(live.el!==el||live.index!==index)throw Error('选项已变化');
        rec={kind:undo?'撤销计量':'修改计量',key:j.key+' / '+j.scope,from,to,status:'正在回读',samples:[]};
        records.unshift(rec);records.length=Math.min(records.length,50);
        Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'selectedIndex').set.call(el,index);
        el.dispatchEvent(new Event('input',{bubbles:true}));
        if(el.isConnected&&el.selectedIndex===index)el.dispatchEvent(new Event('change',{bubbles:true}));
      }finally{if(document.activeElement===el)el.blur();}
      noteEdit('正在核对计量与分值，请等待约 3 秒');
      for(const [ms,time] of [[0,'选择后'],[550,'约 0.55 秒'],[2450,'约 3 秒']]){
        if(ms)await new Promise(r=>setTimeout(r,ms));
        try{
          const r=readUnit(j,false);
          rec.samples.push({time,per:r.per,issues:r.issues.length,points:r.points,ok:r.per===to&&Number.isFinite(r.points),text:r.name.split(' ')[0]+' · 每 '+r.per+' '+r.unit+' · '+r.points+' 分'});
        }catch(err){rec.samples.push({time,ok:false,text:err.message});}
        drawLog();
      }
      const end=rec.samples[2];
      if(!end.ok)throw Error(end.per===from?'计量仍为原值，请核对原页':'无法确认计量 · '+end.text);
      if(!undo)undoLog.push({...j,after:end.points});
      const target=undo?j.points:j.target;
      const link=end.points!== (undo?j.after:j.points);
      const unstable=others(j)!==base||!rec.samples[1].ok||rec.samples[1].points!==end.points||end.issues;
      if(undo&&!unstable&&end.points!==target){
        const check=()=>{
          const r=readUnit(j),f=liveInput(r);
          if(!f||r.per!==to||r.points!==end.points||others(j)!==base)throw Error('计量或其他规则发生变化');
          preflight(f,String(target),target);return f;
        };
        if(batch?.stop)throw Error('已停止，计量已改，请核对原分值 '+target);
        const f=check();
        assign(f,String(target),()=>{if(check()!==f)throw Error('控件变化');},()=>{});
        for(const ms of [550,2450]){
          await new Promise(resolve=>setTimeout(resolve,ms));
          const r=readUnit(j),field=liveInput(r);
          rec.samples.push({time:ms===550?'补回后 0.55 秒':'补回后 3 秒',text:r.points+' 分 · valid='+field?.validity.valid});
          if(r.per!==to||r.points!==target||!field?.validity.valid||others(j)!==base)throw Error('原分值未确认，请核对 '+target);
        }
        rec.status='已撤销计量 · 联动至 '+end.points+' 分，已补回原值 '+target+' 分';
      }else rec.status=unstable?'待核验 · 页面联动或读取不稳定':(undo?'已撤销计量':'计量已切换')+(link?' · ESPN 联动至 '+end.points+' 分':'')+
        (end.points===target?' · 分值匹配':undo?' · 待核验，原分值为 '+target:' · 分值仍有差异，种子为 '+target);
      if(undo&&!unstable){
        const f=liveInput(readUnit(j));
        if(!f?.validity.valid||Number(f.value)!==target)throw Error('请核对计量与原分值 · 目标 '+target+' · '+(f?diagnostic(f):'未找到分值框'));
        commitUndo(j);
      }
      msg=rec.status+'。脚本未提交。';
    }catch(err){msg=(rec?'失败 · ':'未改动 · ')+err.message;if(rec)rec.status=msg;}
    finally{busy=false;refreshUndo();drawLog();if(location.href===j.url){if(!$('section').hidden)run();noteEdit(msg);}}
  }
  const toggleLabel=v=>v?'启用':'停用';
  function controlFor(r){
    const box=boxesByRule.get(r);
    if(!box||!box.isConnected||!box.matches('input[type=checkbox],button[type=button][role=checkbox],button[type=button][role=switch],div[role=checkbox],div[role=switch]')||box.matches(':disabled,[readonly]')||
      box.closest('[inert],[aria-disabled=true],[aria-readonly=true]')||checked(box)!==r.enabled||
      (!visible(box)&&!Array.from(box.labels||[]).some(visible)))return null;
    return box;
  }
  function switchSignature(r,modes){
    return JSON.stringify([r.group,r.unit,r.per,r.condition,r.options,modes.filter(m=>m.group===r.group)]);
  }
  function toggleProblem(e,modes){
    const r=e.left;
    if(!['启用','停用'].includes(e.type)||!r||!e.right)return '无可切换状态';
    if((!positionOK(r,currentSnapshot.modes)&&!fixedEnable(e))||modes.some(m=>m.group===e.group))return '位置模式未匹配';
    if(e.changes.some(c=>!['启用','停用','分值'].includes(c)))return '计量或条件也发生变化';
    if(currentSnapshot.hidden||currentSnapshot.folds||extraControls)return '请先展开并核对计分区';
    if(r.issues.length||r.via!=='section'||!Number.isFinite(r.points))return '需先核对规则';
    if(!controlFor(r))return '未识别到可用的独立复选框';
    return '';
  }
  function readSwitch(j,write=false){
    if(j.url!==location.href)throw Error('页面已切换');
    const root=locate();if(!root)throw Error('计分区不可见');
    const s=scan(root),matches=s.results.filter(r=>r.key===j.key&&r.scope===j.scope);
    if(matches.length!==1)throw Error('未找到唯一对应项');
    const r=matches[0],box=controlFor(r);
    if(!box||r.via!=='section'||switchSignature(r,s.modes)!==j.signature)throw Error('控件、位置或计量已变化');
    if(write&&(s.folds||s.hidden||s.extraMenus.length||r.issues.length||!Number.isFinite(r.points)))throw Error('存在隐藏或未核对控件');
    return {r,box};
  }
  function reviewToggle(j,undo){
    if(busy)return;
    dismiss();stopManual();
    try{
      const from=undo?j.to:j.from,to=!from;
      const {r}=readSwitch(j,true);
      if(r.enabled!==from||r.points!==(undo?j.after:j.points))throw Error('状态或分值已变化，请重新核对');
      pending={job:j,undo,toggle:true};
      $('#reviewTitle').textContent=(undo?'撤销开关':'切换开关')+' · '+j.group+' / '+j.key+' · '+j.scope;
      $('#reviewValue').textContent=toggleLabel(from)+' → '+toggleLabel(to)+' ｜ 当前 '+r.points+' 分'+(undo?'，恢复目标 '+j.points+' 分':'');
      $('#reviewRisk').textContent=(undo?'先恢复开关。若原分值未恢复且输入框可编辑，将尝试恢复原分值。':'仅切换开关，页面联动后按实际分值重新比较。种子目标 '+j.target+' 分。')+'页面可能自动保存，仅限测试联盟。';
      $('#acceptEdit').textContent=undo?'确认撤销':'确认'+toggleLabel(to);
      $('#reviewBox').hidden=false;$('section').scrollTop=0;$('#cancelEdit').focus();
    }catch(e){noteEdit('未改动 · '+e.message);}
  }
  async function applyToggle(j,undo){
    if(busy)return;
    const from=undo?j.to:j.from,to=!from;
    let attempted=false,msg='',rec;
    busy=true;refreshUndo();
    try{
      if(undo&&undoLog[undoLog.length-1]!==j)throw Error('撤销顺序已变化');
      const baseline=others(j),{r,box}=readSwitch(j,true);
      if(r.enabled!==from||r.points!==(undo?j.after:j.points))throw Error('当前状态或分值已变化，请重新读取');
      rec={key:j.key+' / '+j.scope,kind:undo?'撤销开关':'切换开关',from:toggleLabel(from),to:toggleLabel(to),samples:[],status:'正在回读',detail:''};
      records.unshift(rec);records.length=Math.min(50,records.length);
      attempted=true;
      box.click();
      noteEdit('已点击 '+j.key+'，等待约 3 秒核对状态及分值。');
      for(const [delay,time] of [[0,'点击后'],[550,'约 0.55 秒'],[2450,'约 3 秒']]){
        if(delay)await new Promise(resolve=>setTimeout(resolve,delay));
        if(location.href!==j.url||!records.includes(rec))throw Error('页面已变化');
        try{
          const {r:x}=readSwitch(j);
          rec.samples.push({time,ok:x.enabled===to,points:x.points,text:toggleLabel(x.enabled)+' · '+(x.points??'未知')+' 分'});
        }catch(e){rec.samples.push({time,ok:false,text:e.message});}
        drawLog();
      }
      const end=rec.samples[2];
      if(!end.ok)throw Error('开关回弹或无法核对，请检查原页，不自动重试');
      if(!undo&&Number.isFinite(end.points))undoLog.push({...j,after:end.points});
      const settled=rec.samples[1].ok&&rec.samples[1].points===end.points;
      let restored=end.points===j.points;
      if(undo&&!restored&&settled&&Number.isFinite(end.points)&&others(j)===baseline){
        const verify=()=>{
          const {r}=readSwitch(j,true),f=liveInput(r);
          if(!f||r.enabled!==to||r.points!==end.points)throw Error('开关已恢复，原分值尚未恢复，输入框已锁定或变化');
          preflight(f,String(j.points),j.points);
          return f;
        };
        const f=verify();
        assign(f,String(j.points),()=>{if(verify()!==f)throw Error('控件已变化');},()=>{});
        await new Promise(resolve=>setTimeout(resolve,3000));
        const {r}=readSwitch(j);
        const actual=liveInput(r);
        restored=r.enabled===to&&r.points===j.points&&!!actual?.validity.valid;
        rec.samples.push({time:'恢复后',text:toggleLabel(r.enabled)+' · '+r.points+' 分'});
      }
      const unchanged=others(j)===baseline;
      rec.detail=unchanged?'其余可见规则未变化':'其他可见规则或页面结构已变化';
      if(!Number.isFinite(end.points))rec.status='待核验 · 分值不可读，请人工核对';
      else if(!unchanged||!settled)rec.status='待核验 · 状态波动或其他规则变化';
      else if(undo)rec.status=restored?'已撤销 · 开关与原分值均已恢复':'待核验 · 请核对原开关和分值 '+j.points;
      else rec.status='已'+toggleLabel(to)+' · '+(restored?'分值未变':'页面联动 '+j.points+' → '+end.points+' 分')+(end.points===j.target?'，与种子一致':'，种子目标 '+j.target+' 分，仍有分值差异');
      if(undo&&restored&&settled&&unchanged)commitUndo(j);
      msg=j.key+' · '+rec.status+'。脚本未提交。';
    }catch(e){
      msg=(attempted?'请核对原页 · ':'未改动 · ')+e.message;
      if(rec)rec.status='失败 · '+e.message;
    }finally{
      busy=false;refreshUndo();drawLog();
      if(location.href===j.url){if(!$('section').hidden)run();noteEdit(msg);}
    }
  }
  function offerToggle(row,e){
    const why=toggleProblem(e,report.modes);
    if(why){addText(row,'small','仅预览 · '+why);return;}
    const r=e.left;
    const j={toggle:true,key:r.key,group:r.group,scope:r.scope,points:r.points,target:e.right.points,from:r.enabled,to:e.right.enabled,url:previewURL,signature:switchSignature(r,currentSnapshot.modes)};
    const btn=addText(row,'button',j.to?'勾选启用':'取消勾选','toggleOne');
    btn.type='button';btn.disabled=busy;
    addText(row,'small','开关可能联动分值，将记录实际结果以便撤销。');
    btn.onclick=()=>{if(btn.isConnected&&report?.entries.includes(e))reviewToggle(j,false);};
  }
  function chainOK(e){
    const a=e.left,b=e.right;
    if(!a||!b||!b.enabled||!Number.isFinite(b.points)||a.unit!==b.unit||
       !['启用','修改'].includes(e.type)||e.changes.some(x=>!['启用','计量','选项','分值'].includes(x)))return false;
    if(a.enabled)return !!unitJob(e);
    if(toggleProblem({...e,changes:['启用']},report.modes))return false;
    if(a.per===b.per)return !e.changes.includes('选项');
    return [a,b].every(x=>x.options.length===1&&Number(x.options[0])===x.per);
  }
  function offerChain(row,e){
    if(!chainOK(e))return;
    const btn=addText(row,'button','一次确认 · 应用此规则','chainOne');
    btn.type='button';btn.disabled=busy;
    const seed=importedSeed;
    btn.onclick=()=>{
      if(busy||seed!==importedSeed||!report?.entries.includes(e)||previewURL!==location.href)return;
      dismiss();stopManual();
      const a=e.left,b=e.right;
      pending={chain:true,e,seed,url:previewURL};
      $('#reviewTitle').textContent='应用单条规则 · '+a.group+' / '+a.key+' · '+a.scope;
      $('#reviewValue').textContent=describeRule(a)+' → '+describeRule(b);
      $('#reviewRisk').textContent='按需启用、调整计量、补填分值。每步回读约 3 秒，联动后已匹配的步骤跳过。异常停止，已改动部分可逐步撤销。小数将复核步长。仅限测试联盟，脚本不提交，页面可能自动保存。';
      $('#acceptEdit').textContent='确认应用此规则';
      $('#reviewBox').hidden=false;$('section').scrollTop=0;$('#cancelEdit').focus();
    };
  }
  async function applyChain({e,seed,url,bulk=false}){
    if(busy)return;
    const start=e.left,target=e.right,id={key:e.key,group:e.group,scope:e.scope,url};
    const fingerprint=x=>JSON.stringify([x.enabled,x.points,x.unit,x.per,x.options,x.condition]);
    let count=0;
    const ensure=(ok,why)=>{if(!ok)throw Error(why);};
    try{
      const base=others(id);
      let phase=0;
      for(;;){
        ensure(url===location.href&&seed===importedSeed&&!$('#diffPane').hidden,'页面或种子已切换');
        run();
        ensure(report&&others(id)===base&&!report.modes.some(m=>m.group===id.group),'其他规则或位置发生变化');
        const item=report.entries.find(x=>x.key===id.key&&x.scope===id.scope&&x.group===id.group);
        const r=item?.left;
        ensure(r&&item.right&&!r.issues.length&&r.via==='section'&&Number.isFinite(r.points)&&
          !currentSnapshot.hidden&&!currentSnapshot.folds&&!extraControls&&(positionOK(r,currentSnapshot.modes)||fixedScore(item)||fixedEnable(item)),'规则或控件需核对');
        if(!count)ensure(fingerprint(r)===fingerprint(start),'确认前规则已变化');
        if(item.type==='相同'){
          noteEdit(id.key+' · 已匹配种子，执行 '+count+' 步。脚本未提交，可逐步撤销。');return count;
        }
        if(bulk)await guardBatch();
        const last=records[0],depth=undoLog.length;
        if(!target.enabled){
          ensure(bulk&&!phase&&canDisable(item),'停用后分值或开关未匹配，请检查并按需撤销');
          phase=4;
          await applyToggle({...id,toggle:true,points:r.points,target:target.points,from:true,to:false,signature:switchSignature(r,currentSnapshot.modes)},false);
        }else if(!r.enabled){
          ensure(!phase&&chainOK(item),'开关或条件已变化');
          phase=1;
          await applyToggle({...id,toggle:true,points:r.points,target:target.points,from:false,to:true,signature:switchSignature(r,currentSnapshot.modes)},false);
        }else if(r.per!==target.per){
          const j=unitJob(item);
          ensure(phase<2&&start.per!==target.per&&r.per===start.per&&j,'计量未获确认或选项不可用');
          phase=2;await applyUnit(j,false);
        }else{
          const why=reason(item,report.modes);
          ensure(phase<3&&!why,why||'分值仍不匹配');
          const check=preflight(liveInput(r),String(target.points),target.points);
          phase=3;
          await applyScore({...id,from:r.points,to:target.points,signature:JSON.stringify([r.group,r.unit,r.per,r.condition,r.options,currentSnapshot.modes.filter(m=>m.group===r.group)])},false,check.implicit);
        }
        const rec=records[0];
        ensure(rec&&rec!==last&&undoLog.length===depth+1&&!/失败|待核验|正在/.test(rec.status)&&rec.samples[1]?.ok&&rec.samples[2]?.ok,
          rec&&rec!==last?rec.status:$('#editStatus').textContent);
        if(bulk)recordStep(rec);
        count++;
      }
    }catch(err){noteEdit(id.key+' · 已停止，已核对 '+count+' 步。'+err.message+'。请检查当前值和操作记录，脚本未提交。');}
  }
  function offer(row,e){
    if(e.type!=='相同')addText(row,'small',impact(e)+(impact(e)==='每码比率相同'?' · 注意取整方式':''));
    if(centRisk(e.right?.points)&&e.type!=='相同')addText(row,'small','小数截断风险 · 若页面改值，停止并核对，不自动近似','warn');
    offerChain(row,e);
    const unit=unitJob(e);
    if(unit){
      const btn=addText(row,'button','调整计量 · 每 '+unit.from+' → 每 '+unit.to,'toggleOne');
      btn.type='button';btn.disabled=busy;btn.onclick=()=>{if(btn.isConnected&&report?.entries.includes(e))reviewUnit(unit,false);};
      return;
    }
    if(e.changes.includes('计量')){addText(row,'small','仅预览 · 需匹配位置和可用的原生 Every 选项','warn');return;}
    if(['启用','停用'].includes(e.type))return offerToggle(row,e);
    if(e.type==='相同')return;
    const why=reason(e,report.modes);
    if(why){addText(row,'small','仅预览 · '+why);return;}
    const r=e.left;
    const job={key:r.key,scope:r.scope,group:r.group,url:previewURL,from:r.points,to:e.right.points,
      signature:JSON.stringify([r.group,r.unit,r.per,r.condition,r.options,currentSnapshot.modes.filter(m=>m.group===r.group)])};
    const btn=addText(row,'button','填入此项 · '+job.from+' → '+job.to,'fillOne');
    btn.type='button';btn.disabled=busy;
    try{
      const check=preflight(liveInput(r),String(job.to),job.to);
      if(check.implicit)addText(row,'small','小数填入后将自动复核步长','warn');
    }catch(err){addText(row,'small',err.message,'warn');btn.disabled=true;}
    const manual=addText(row,'button','手动输入诊断','soft');
    manual.type='button';manual.disabled=busy;manual.onclick=()=>armManual(job);
    const source=importedSeed;
    btn.onclick=()=>{if(source===importedSeed&&btn.isConnected&&report?.entries.includes(e))reviewScore(job,false);};
  }
  let report=null;
  function clearDiff(){
    dismiss();
    $('#cross').hidden=true;report=null;$('#batchOpen').hidden=true;
    for(const id of ['canFill','diffTotals','targetName','scopeNote','modeChanges','diffRows','diffCount','diffType','diffGroup'])$('#'+id).textContent='';
  }
  function addText(root,tag,msg,cls=''){
    const el=document.createElement(tag);el.className=cls;el.textContent=msg;root.append(el);return el;
  }
  function describeRule(r){
    if(!r)return '未读取';
    const c=r.condition;
    return (r.enabled===true?'启用':r.enabled===false?'停用':'未知')+' · '+(r.points??'?')+' 分 / '+(r.per??'?')+' '+r.unit+
      (c?' · '+c.metric+' '+(c.min??'−∞')+' 至 '+(c.max??'∞')+' · '+c.period:'')+
      (r.options.length?' · 选项 '+r.options.join(' / '):'')+(r.locked?' · 已锁定':'');
  }
  let batch=null;
  const panel=$('section'),bar=$('header'),grip=$('header strong');
  const floatKey='jffl.06.panel';
  let origin=null,drag=null;
  try{
    const mem=JSON.parse(localStorage.getItem(floatKey));
    if(Number.isFinite(mem?.x)&&Number.isFinite(mem?.y)){origin=mem}
  }catch{}
  function fit(){
    const w=host.offsetWidth,h=host.offsetHeight;
    if(!w||!h)return;
    const edge=Math.max(8,innerWidth-w-12);
    const x=origin?origin.x:edge;
    const y=origin?origin.y:panel.hidden?innerHeight-h-68:Math.max(12,innerHeight*.055);
    host.style.left=Math.max(8,Math.min(edge,x))+'px';
    host.style.top=Math.max(8,Math.min(innerHeight-h-8,y))+'px';
  }
  function savePosition(){
    try{localStorage.setItem(floatKey,JSON.stringify(origin))}catch{}
  }
  bar.onpointerdown=e=>{
    if(e.button!==0||e.target.closest('button')||!e.isPrimary)return;
    const r=host.getBoundingClientRect();
    drag={id:e.pointerId,x:e.clientX-r.left,y:e.clientY-r.top};
    bar.setPointerCapture(e.pointerId);e.preventDefault();
  };
  bar.onpointermove=e=>{
    if(drag?.id!==e.pointerId)return;
    origin={x:e.clientX-drag.x,y:e.clientY-drag.y};fit();
  };
  bar.onlostpointercapture=bar.onpointercancel=bar.onpointerup=e=>{
    if(drag?.id===e.pointerId){drag=null;savePosition()}
  };
  grip.onkeydown=e=>{
    if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;
    e.preventDefault();const r=host.getBoundingClientRect();
    origin={x:r.left+({ArrowLeft:-24,ArrowRight:24}[e.key]||0),y:r.top+({ArrowUp:-24,ArrowDown:24}[e.key]||0)};
    fit();savePosition();
  };
  let scrollBefore=0;
  function fold(on){
    if(on)scrollBefore=panel.scrollTop;
    panel.classList.toggle('mini',on);$('#fold').textContent=on?'展开':'收起';
    $('#fold').setAttribute('aria-expanded',String(!on));
    panel.scrollTop=on?0:scrollBefore;fit();
  }
  $('#fold').onclick=()=>fold(!panel.classList.contains('mini'));
  new ResizeObserver(fit).observe(host);window.addEventListener('resize',fit);
  function guide(title,desc,level=''){
    $('#hint').className=level;$('#hintTitle').textContent=title;$('#hintNext').textContent=desc;
    $('#inspect').hidden=level!=='bad'||!records.length;
  }
  $('#inspect').onclick=()=>{$('#log').open=true;panel.scrollTop+=$('#log').getBoundingClientRect().top-bar.getBoundingClientRect().bottom-8};
  function problem(msg){
    const next=/stepMismatch|步长|校验未通过/.test(msg)?'核对原页分值并点击空白处。等 3 秒后检查校验结果，未通过请勿提交。':
      /快照|已变化|外部|切换/.test(msg)?'页面与记录不一致。核对手动改动和联盟，重新读取后再决定是否撤销。':
      /目标|回弹|回读/.test(msg)?'对照目标值和原页实际值。若有偏差，请先撤销并核对备份。':
      '保留当前页面，检查下方提示和操作记录。确认原值前请勿提交。';
    guide('需要核对 · 已停止',next,'bad');
  }
  function showOutcome(text,reason=''){
    fold(false);panel.scrollTop=0;
    if(text.includes('撤销完成'))guide('已恢复批次开始时的配置','可导出批量报告。与目标种子的差异重新出现属于正常现象。','ok');
    else if(text.includes('停止')){
      if((text+reason).includes('用户已停止'))guide('已按要求停止','已执行的操作仍保留。请核对原页，按需撤销或导出报告。','warn');
      else problem(text+' '+reason);
    }else guide('所选规则已通过页面回读','请核对剩余差异。可导出报告或撤销整批。脚本未点击保存。','ok');
  }

  const stateKey=r=>JSON.stringify([r.group,r.key,r.scope,r.enabled,r.points,r.unit,r.per,r.options,r.condition]);
  const pageKey=()=>JSON.stringify([currentSnapshot.modes,currentSnapshot.rules.map(stateKey).sort()]);
  function impact(e){
    const a=e.left,b=e.right;
    if(!a||!b||e.type==='需核对')return '缺项或读取不确定';
    if(!a.enabled&&!b.enabled)return '停用参数变化';
    if(a.enabled!==b.enabled)return b.enabled?'启用计分':'停用计分';
    if(a.condition||b.condition||a.unit!==b.unit)return '条件或奖励变化';
    if(a.per===b.per)return e.changes.includes('选项')?'选项变化':'分值变化';
    if(![a,b].every(x=>x.unit==='yard'&&x.options.length===1&&Number(x.options[0])===x.per))return '计量变化，需复核';
    return a.points*b.per===b.points*a.per?'每码比率相同':'每码比率变化';
  }
  function positionPlan(base,goal){
    const result=[], config=r=>JSON.stringify([r.enabled,r.points,r.per,r.unit,r.condition,r.options]);
    const groups=new Set([...base.modes,...goal.modes].filter(m=>!/^same for all positions$/i.test(m.value.trim())).map(m=>m.group));
    for(const group of groups){
      const mode=s=>s.modes.find(m=>m.group===group)?.value.trim()||'';
      const split=s=>/^(by position|custom by position|position specific|different (for|by) position(s)?)$/i.test(mode(s));
      const all=s=>/^same for all positions$/i.test(mode(s));
      const rows=s=>s.rules.filter(r=>r.group===group);
      const left=rows(base),right=rows(goal);
      const scopes=rs=>[...new Set(rs.map(r=>r.scope))].sort().join(',');
      const partial=base.hidden||goal.hidden||base.folds||goal.folds;
      for(const key of new Set([...left,...right].map(r=>r.key))){
        const a=left.filter(r=>r.key===key),b=right.filter(r=>r.key===key);
        const known=rs=>rs.every(r=>!['ALL','UNSPECIFIED','UNKNOWN'].includes(r.scope));
        function add(r,t,why,ok=false){
          if(ok&&config(r)===config(t))return;
          if(partial&&ok){ok=false;why='快照不完整，保留基准';}
          result.push({group,key,scope:r?.scope||'—',from:r?describeRule(r):'未读取',to:t?describeRule(t):'未读取',sourceScope:t?.scope||'—',why,ok,
            alternatives:!t?b.map(x=>x.scope+' '+describeRule(x)):[]});
        }
        if(!a.length){for(const t of b)add(null,t,'基准缺少该规则，不创建');continue;}
        for(const r of a){
          if(!b.length){add(r,null,'目标缺项，保留基准');continue;}
          if(split(base)&&split(goal)&&known(a)&&known(b)){
            const t=b.find(x=>x.scope===r.scope);
            if(!t)add(r,null,'目标无对应位置，保留基准');
            else if(r.scope==='OTHER'&&(scopes(a)!==scopes(b)||scopes(left)!==scopes(right)))add(r,t,'OTHER 覆盖范围不同，保留基准');
            else add(r,t,'同位置匹配',true);
          }else if(split(base)&&known(a)&&all(goal)&&b.length===1&&b[0].scope==='ALL'){
            add(r,b[0],'将 ALL 分配到已有位置',true);
          }else if(all(base)&&r.scope==='ALL'&&split(goal)&&known(b)){
            if(b.some(x=>x.scope==='OTHER')&&scopes(b)===scopes(right)&&b.every(t=>config(t)===config(b[0])))add(r,b[0],'各位置一致，可合并为 ALL',true);
            else add(r,null,new Set(b.map(config)).size>1?'各位置分值或条件不同，不合并':'位置覆盖不完整，不合并');
          }else add(r,null,'位置模式未确认，保留基准');
        }
        if(split(base)&&split(goal))for(const t of b)if(!a.some(r=>r.scope===t.scope))add(null,t,'基准缺少该位置，不创建');
      }
    }
    return result;
  }
  function showPlan(r,base,goal){
    const box=$('#positionPlan');box.textContent='';
    if(!r.positions.length)return;
    const options=r.positions.filter(x=>x.ok);
    addText(box,'b','位置迁移 · 可选 '+options.length+' 行 · 保留或跳过 '+(r.positions.length-options.length)+' 行');
    addText(box,'p','导出只改变勾选的行。保留基准的位置模式、其他分类和未选规则。');
    const choices=[];
    for(const x of r.positions){
      const line=addText(box,'article','');
      const label=addText(line,'label','');
      if(x.ok){
        const cb=document.createElement('input');cb.type='checkbox';cb.style.cssText='display:inline-block;width:auto;margin-right:8px';
        label.append(cb);choices.push({cb,x});
      }
      label.append(document.createTextNode(x.group+' · '+x.key+' / '+x.scope+' · '+x.why));
      addText(line,'small','基准 '+x.from);
      addText(line,'small','目标 '+(x.alternatives.length?x.alternatives.join(' ｜ '):x.sourceScope+' '+x.to),x.ok?'desired':'warn');
    }
    if(!choices.length)return;
    const btn=addText(box,'button','请选择位置');btn.type='button';btn.disabled=true;
    const selected=()=>choices.filter(c=>c.cb.checked);
    for(const c of choices)c.cb.onchange=()=>{btn.disabled=!selected().length;btn.textContent='导出适配种子 · '+selected().length+' 行';};
    const msg=addText(box,'small','');
    btn.onclick=async()=>{
      try{
        const list=selected();if(!list.length)return;
        const data=JSON.parse(JSON.stringify(base));
        data.meta={name:'JFFL 位置适配 · '+list.length+' 行',description:'基于基准配置，仅合入选中的位置规则。请重新比较后再使用。'};
        for(const {x} of list){
          const dest=data.rules.find(a=>a.key===x.key&&a.scope===x.scope);
          const src=goal.rules.find(a=>a.key===x.key&&a.scope===x.sourceScope);
          Object.assign(dest,{enabled:src.enabled,points:src.points,per:src.per,options:src.options.slice()});
        }
        const checked=await importer.parse(JSON.stringify(data),'json');
        if(fileResult!==r||!btn.isConnected)return;
        saveLocal(checked,'JFFL-Position-Adapted');msg.textContent='已请求下载，请与基准文件重新比较。';
      }catch(e){msg.textContent='未导出 · '+e.message;}
    };
  }
  function compareFiles(base,goal){
    const result=compareScoring(base,goal);
    const groups=result.modes.map(m=>({...m,baseRows:base.rules.filter(r=>r.group===m.group).length,goalRows:goal.rules.filter(r=>r.group===m.group).length}));
    const entries=result.entries.filter(e=>!groups.some(g=>g.group===e.group));
    const rows=entries.filter(e=>e.type!=='相同').map(e=>({key:e.key,scope:e.scope,group:e.group,type:e.type,impact:impact(e),current:describeRule(e.left),target:describeRule(e.right)}));
    const info=s=>({name:s.meta?.name||'未命名',rows:s.rules.length,hidden:s.hidden,folds:s.folds});
    return {version:'0.6-C.1',readOnly:true,positions:positionPlan(base,goal),base:info(base),goal:info(goal),same:entries.length-rows.length,groups,rows};
  }
  let fileResult=null,fileTicket=0;
  function resetFiles(){
    fileTicket++;fileResult=null;$('#positionPlan').textContent='';$('#fileSummary').textContent='';$('#fileRows').textContent='';$('#fileExport').hidden=true;
  }
  function displayFiles(r){
    fileResult=r;
    $('#fileSummary').textContent='基准 '+r.base.rows+' 行 → 目标 '+r.goal.rows+' 行 · 相同 '+r.same+' · 差异与核对 '+r.rows.length+' · 位置冲突 '+r.groups.length+' 组';
    const out=$('#fileRows');
    if(r.base.hidden||r.goal.hidden||r.base.folds||r.goal.folds)addText(out,'p','文件含隐藏或疑似折叠项目，请补全后复核。','warn');
    for(const g of r.groups)addText(out,'p',g.group+' · 暂缓比较 '+g.baseRows+' / '+g.goalRows+' 行 · '+(g.left.join()||'未读取')+' → '+(g.right.join()||'未读取'),'warn');
    for(const row of r.rows){
      const el=addText(out,'article','');
      addText(el,'b',row.key+' / '+row.scope+' · '+row.impact);
      addText(el,'small','基准　'+row.current);
      addText(el,'small','目标　'+row.target,'desired');
    }
    $('#fileExport').hidden=false;
  }
  async function compareLocal(baseFile,goal){
    resetFiles();const ticket=fileTicket;
    try{
      if(!baseFile||!goal)throw Error('请选择基准与目标文件');
      const base=await importer.readFile(baseFile);
      const target=goal instanceof File?await importer.readFile(goal):goal;
      if(ticket===fileTicket){displayFiles(compareFiles(base,target));showPlan(fileResult,base,target);}
    }catch(e){if(ticket===fileTicket)$('#fileSummary').textContent='无法比较 · '+e.message;}
  }
  $('#fileExport').onclick=()=>{if(fileResult)saveLocal(fileResult,'JFFL-Compatibility')};
  $('#baseLocal').onchange=e=>compareLocal(e.target.files[0],importedSeed);
  function canDisable(e){
    return e.type==='停用'&&e.left?.enabled===true&&e.right?.enabled===false&&e.right.points===0&&
      !importedSeed.hidden&&!importedSeed.folds&&!toggleProblem(e,report.modes);
  }
  function leagueLabel(){
    const id=new URL(location.href).searchParams.get('leagueId');
    return /^\d+$/.test(id||'')?'目标联盟 #'+id:'当前 ESPN 页面 · 请核对目标联盟';
  }
  function migration(){
    const entries=report.entries.filter(e=>e.type!=='相同');
    const rows=entries.map(e=>{
      const allowed=eligible(e);
      const why=allowed?(optIn(e)||centRisk(e.right?.points)||e.type==='停用'||impact(e)==='每码比率相同'?'需手动勾选':'可批量执行'):
        !e.left||!e.right?'单侧缺项，保留原状':e.type==='需核对'?'身份或读取不确定':
        e.type==='停用'?'停用目标非零、来源不完整或开关不可用':
        e.type==='停用项调整'?'双方停用，仅记录差异':
        e.key==='rec.rec'&&!e.left.enabled?'REC 保护 · 请手动核实接球开关与 PPR 分值':
        e.type==='启用'&&e.right.points===0?'目标为启用零分，请核对来源开关':
        e.changes.includes('选项')?'计量选项不一致，请核对种子 options 与页面':
        e.type==='启用'?toggleProblem(e,report.modes)||'启用联动需核对':reason(e,report.modes)||'请核对输入控件限制';
      return {group:e.group,key:e.key,scope:e.scope,type:e.type,impact:impact(e),allowed,why,current:describeRule(e.left),target:describeRule(e.right)};
    });
    return {version:'0.6-C.1',seed:importedSeed.meta?.name||'未命名',currentRows:currentSnapshot.rules.length,
      sourceRows:importedSeed.rules.length,sourceHidden:importedSeed.hidden,sourceFolds:importedSeed.folds,
      currentHidden:currentSnapshot.hidden,currentFolds:currentSnapshot.folds,
      conflicts:report.modes,positions:positionPlan(currentSnapshot,importedSeed),rows};
  }
  function saveLocal(data,file){
    const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
    a.href=url;a.download=file+'-'+Date.now()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  function renderMigration(){
    const m=migration(),n=m.rows.filter(x=>x.allowed).length,k=m.rows.filter(x=>x.allowed&&x.type==='停用').length;
    $('#cross').hidden=false;
    const pendingRows=m.rows.filter(r=>['仅当前','仅种子','需核对'].includes(r.type)).length;
    const optional=m.rows.filter(r=>r.allowed&&r.why==='需手动勾选').length;
    $('#crossInfo').textContent=leagueLabel()+' · 当前 '+m.currentRows+' 行，来源 '+m.sourceRows+' 行。差异中可选 '+n+' 项（需手动勾选 '+optional+' 项），暂不可写 '+(m.rows.length-n-pendingRows)+' 项。单侧或需核对 '+pendingRows+' 项，另有位置冲突 '+m.conflicts.length+' 组。';
    const out=$('#crossRows');out.textContent='';
    for(const r of m.rows)addText(out,'small',r.group+' / '+r.key+' / '+r.scope+' · '+r.type+' · '+r.impact+' · '+r.why,r.allowed&&r.type!=='停用'?'':'warn');
    $('#crossNote').textContent=(m.sourceHidden||m.sourceFolds?'来源可能不完整，批量停用已禁用。':'')+'只比较已读取行。种子未记录来源联盟编号，请核对名称。先备份目标联盟，再选择要执行的差异。';
  }
  function checkFresh(){
    if(busy||batch||!report||!currentSnapshot||previewURL!==location.href||liveKey()!==pageKey())throw Error('页面已变化或未展开，请重新读取');
  }
  $('#backupNow').onclick=async()=>{
    try{
      checkFresh();
      const key=pageKey(),copy=codec.normalize({...currentSnapshot,meta:{name:'JFFL 目标联盟备份 '+new Date().toISOString(),description:'当前可见计分配置，导入后仍需核对差异'}});
      const restored=await importer.parse(JSON.stringify(copy),'json');
      checkFresh();if(pageKey()!==key)throw Error('备份期间配置已改变');
      saveLocal(restored,'JFFL-Target-Backup');
      $('#crossNote').textContent='已请求下载 '+restored.rules.length+' 行备份。请确认文件已保存。';
    }catch(e){$('#crossNote').textContent='备份未生成 · '+e.message;}
  };
  $('#exportCheck').onclick=()=>{
    try{checkFresh();saveLocal(migration(),'JFFL-Migration-Check');}
    catch(e){$('#crossNote').textContent=e.message;}
  };
  function eligible(e){
    if(canDisable(e))return true;
    if(!e.right?.enabled||!e.left||!Number.isFinite(e.right.points))return false;
    if(chainOK(e))return true;
    if(reason(e,report.modes))return false;
    try{preflight(liveInput(e.left),String(e.right.points),e.right.points);return true;}catch{return false;}
  }
  function actionPlan(e){
    const a=e.left,b=e.right,out=[];
    if(a.enabled!==b.enabled)out.push(b.enabled?'启用':'停用');
    if(b.enabled&&a.per!==b.per)out.push('调整计量');
    if(b.enabled&&(out.length||a.points!==b.points))out.push(out.length?'核对联动，按需填分':'直接填分');
    return out;
  }
  function batchMenu(selected){
    const btn=$('#batchOpen'),items=selected.filter(eligible);
    btn.hidden=!items.length;
    btn.disabled=busy||!!batch;
    btn.textContent='选择要修改的规则 · '+items.length+' 项';
    btn.onclick=()=>{
      if(batch||busy||previewURL!==location.href||!items.every(e=>report?.entries.includes(e)))return;
      dismiss();stopManual();
      const box=$('#batchList');box.hidden=false;
      const initialKey=pageKey();
      const choices=items.map(e=>{
        const line=addText(box,'label','');
        line.style.cssText='display:block;padding:9px 0;border-bottom:1px solid #405569';
        const cb=document.createElement('input');cb.type='checkbox';cb.checked=!optIn(e)&&!centRisk(e.right.points)&&e.type!=='停用'&&impact(e)!=='每码比率相同';cb.style.cssText='width:auto;margin-right:8px';
        line.append(cb,document.createTextNode(e.type+' · '+e.group+' · '+e.key+' / '+e.scope));
        addText(line,'small',actionPlan(e).join(' → '));
        addText(line,'small',describeRule(e.left)+' → '+describeRule(e.right));
        if(optIn(e))addText(line,'small','无位置选择器 · 核实分组、开关和分值后手动勾选','warn');
        if(centRisk(e.right.points))addText(line,'small','小数截断风险 · 默认不选，建议先在测试联盟手动验证','warn');
        return {cb,e};
      });
      const update=()=>{
        const list=choices.filter(c=>c.cb.checked).map(c=>c.e);
        $('#acceptEdit').disabled=!list.length;
        $('#acceptEdit').textContent='确认执行 '+list.length+' 项 · 停用 '+list.filter(e=>e.type==='停用').length+' 项';
        $('#reviewValue').textContent=leagueLabel()+' · 已选 '+list.length+' 项 · '+(list.length>10?'每 10 项暂停核对，共 '+Math.ceil(list.length/10)+' 段':'单段执行');
        const count=t=>list.filter(e=>actionPlan(e).includes(t)).length;
        $('#reviewValue').textContent+=' · 启用 '+count('启用')+' · 停用 '+count('停用')+' · 计量 '+count('调整计量')+' · 直接填分 '+count('直接填分')+' · 联动后按需填分 '+count('核对联动，按需填分');
        pending={batch:true,list,seed:importedSeed,url:previewURL,snapshot:initialKey};
      };
      for(const c of choices){c.initial=c.cb.checked;c.cb.onchange=update;}
      quick.textContent='';
      for(const [text,restore] of [['恢复默认勾选',true],['全部取消',false]]){
        const btn=addText(quick,'button',text,'soft');btn.type='button';
        btn.onclick=()=>{for(const c of choices)c.cb.checked=restore&&c.initial;update();};
      }
      const search=document.createElement('input');search.placeholder='查找分类或规则 · 仅筛选显示，不改变勾选';
      search.oninput=()=>{for(const c of choices)c.cb.parentElement.hidden=!c.cb.parentElement.textContent.toLowerCase().includes(search.value.trim().toLowerCase());};
      quick.append(search);
      $('#reviewTitle').textContent='03　确认批量修改 · '+(importedSeed.meta?.name||'未命名种子');
      $('#reviewValue').textContent=leagueLabel()+' · 仅执行勾选项';
      $('#reviewRisk').textContent='仅限测试联盟。无位置分组的启用及 IDP 修改、小数风险、停用和每码比率相同项默认不选。停用可能清零。位置冲突、未匹配和筛选外项目跳过。无位置选项的 Kicking、D/ST、Miscellaneous 仅允许唯一匹配的分值修改。每步约 3 秒，异常会停止，已修改部分可逐步撤销。脚本不提交，页面可能自动保存。';
      update();$('#reviewBox').hidden=false;$('section').scrollTop=0;$('#cancelEdit').focus();
    };
  }
  function startClock(info,total){
    batch.info=info;batch.url=location.href;
    panel.classList.add('running');panel.scrollTop=0;
    guide(batch.reversing?'正在恢复原配置':'正在应用所选规则','保持页面在前台。可拖动或收起窗口，暂停和停止仍可使用。');
    info.pauses=[];info.checkpoints=[];
    $('#pauseBatch').hidden=false;$('#pauseBatch').textContent='暂停';
    $('#meter').hidden=false;$('#meter').max=total;$('#meter').value=0;
    $('#elapsed').textContent='';
  }
  function markProgress(n){
    const info=batch.info;
    const seconds=Math.round((Date.now()-Date.parse(info.at))/1000);
    $('#meter').value=n;
    $('#elapsed').textContent=n+' / '+$('#meter').max+' · 已用 '+seconds+' 秒';
    if(n%10===0||n===$('#meter').max)info.checkpoints.push({completed:n,seconds});
  }
  function endClock(){
    panel.classList.remove('running');batch.info.elapsedMs=Date.now()-Date.parse(batch.info.at);
    $('#pauseBatch').hidden=true;$('#meter').hidden=true;
    $('#elapsed').textContent='本次用时 '+Math.round(batch.info.elapsedMs/1000)+' 秒';
  }
  function pauseFor(reason){
    if(!batch||batch.stop||batch.paused)return;
    batch.paused=true;batch.info.pauses.push({reason,at:new Date().toISOString()});
    $('#pauseBatch').textContent='继续并复核';
    $('#elapsed').textContent=reason+' · 当前步回读后暂停';
  }
  $('#pauseBatch').onclick=()=>{
    if(!batch)return;
    if(!batch.paused)return pauseFor('手动暂停');
    if(document.hidden||!document.hasFocus())return;
    guide('继续核对中','请保持前台，页面变化会停止后续操作。');batch.paused=false;$('#pauseBatch').textContent='暂停';
    batch.info.pauses[batch.info.pauses.length-1].resumed=new Date().toISOString();
  };
  window.addEventListener('blur',()=>pauseFor('窗口失焦'));
  document.addEventListener('visibilitychange',()=>{if(document.hidden)pauseFor('页面转入后台');});
  async function guardBatch(){
    const b=batch;
    if(document.hidden||!document.hasFocus())pauseFor('窗口失焦');
    if(b.paused){
      const n=Number($('#meter').value),total=Number($('#meter').max),unit=b.reversing?'步':'项';
      const why=b.info.pauses[b.info.pauses.length-1]?.reason||'暂停';
      $('#elapsed').textContent='已暂停 · 已核对 '+n+' / '+total+' '+unit+' · 剩余 '+(total-n)+' '+unit;
      guide(why,'核对当前页面后点击「继续并复核」。停止会保留已执行的操作。','warn');
    }
    while(b.paused&&!b.stop&&location.href===b.url)await new Promise(r=>setTimeout(r,150));
    if(b.stop)throw Error('用户已停止');
    if(location.href!==b.url||document.hidden||!document.hasFocus())throw Error('页面或焦点变化');
    if(!b.reversing&&liveKey()!==b.history.keys[b.history.keys.length-1])throw Error('页面与上一步快照不一致，停止后续写入');
  }
  $('#batchStop').onclick=()=>{if(batch){batch.stop=true;$('#batchStop').textContent='已请求停止，等待本步回读';}};
  ui.addEventListener('click',ev=>{
    if(batch&&ev.target.closest('button')&&!ev.target.closest('#batchStop,#pauseBatch,#fold')){
      ev.preventDefault();ev.stopImmediatePropagation();
    }
  },true);
  const batches=[];
  function liveKey(){
    const root=locate();
    if(!root)throw Error('计分区域不可见');
    const s=scan(root);
    if(s.hidden||s.folds||s.extraMenus.length)throw Error('请展开并核对全部计分区');
    return JSON.stringify([s.modes,s.results.map(stateKey).sort()]);
  }
  function remaining(h){
    const n=undoLog.length-h.offset;
    return n>0&&n<=h.jobs.length&&h.jobs.slice(0,n).every((j,i)=>undoLog[h.offset+i]===j)?n:0;
  }
  function latestBatch(){
    return [...batches].reverse().find(h=>h.url===location.href&&remaining(h));
  }
  function showHistory(){
    const h=latestBatch(),last=batches[batches.length-1],btn=$('#rollback');
    btn.hidden=!h;btn.disabled=!!batch||busy;
    if(h)btn.textContent='撤销整批 · 第 '+h.data.id+' 批 · 剩余 '+remaining(h)+' 步';
    $('#batchReport').hidden=!last;
    if(!last)return;
    $('#reportTitle').textContent='本页批量报告 · '+batches.length+' 批';
    const out=$('#reportBody');out.textContent='';
    for(const entry of [...batches].reverse()){
      const d=entry.data;
      addText(out,'b','第 '+d.id+' 批 · '+d.name+' · 写入'+d.result+(d.rollbackStatus?' ｜ '+d.rollbackStatus:''));
      addText(out,'small','完成 '+d.done+' / '+d.plan.length+' 项 · 记录 '+d.steps.length+' 步');
      if(d.valueMismatch)addText(out,'small',d.valueMismatch.key+' · 目标 '+d.valueMismatch.requested+'，实际 '+(d.valueMismatch.actual??'未读取'),'warn');
      for(const p of d.plan)addText(out,'small',p.key+' / '+p.scope+' · '+p.status+' · '+p.before+' → '+p.target);
      for(const a of d.recovery)addText(out,'small',a.result);
    }
  }
  $('#saveReport').onclick=()=>{
    const data={version:'0.6-C.1',generated:new Date().toISOString(),batches:batches.map(h=>h.data)};
    const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
    a.href=url;a.download='JFFL-Batch-Report-'+Date.now()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  };
  function recordStep(rec){
    const h=batch.history,j=undoLog[undoLog.length-1];
    if(h.url!==location.href||!j||h.offset+h.jobs.length+1!==undoLog.length)throw Error('撤销记录已变化');
    const key=liveKey();
    h.jobs.push(j);h.keys.push(key);
    h.data.plan[h.data.done].actualSteps++;
    h.data.steps.push({key:j.key,scope:j.scope,action:rec.kind,from:rec.from,to:rec.to,requested:rec.requested,status:rec.status,at:new Date().toISOString()});
  }
  $('#rollback').onclick=()=>{
    const h=latestBatch();if(!h||busy||batch)return;
    dismiss();stopManual();
    const n=remaining(h);
    pending={rollback:h,n};
    $('#reviewTitle').textContent='撤销第 '+h.data.id+' 批 · '+h.data.name;
    $('#reviewValue').textContent='倒序恢复 '+n+' 步';
    const box=$('#batchList');box.hidden=false;
    for(const s of h.data.steps.slice(0,n).reverse())addText(box,'small',s.key+' / '+s.scope+' · '+s.action+' · '+s.to+' → '+s.from);
    $('#reviewRisk').textContent='请保持 ESPN 窗口在前台。恢复计量时会按需补回本批原分值。页面有变动时停止，避免覆盖手工修改。脚本不提交，ESPN 可能自动保存。';
    $('#acceptEdit').textContent='确认整批撤销';
    $('#reviewBox').hidden=false;$('section').scrollTop=0;$('#cancelEdit').focus();
  };
  async function rollbackBatch(h,n){
    if(batch||busy||!n||h!==latestBatch()||remaining(h)!==n)return;
    const stop=$('#batchStop'),progress=$('#batchProgress'),a={at:new Date().toISOString(),requested:n,restored:0,result:'正在恢复'};
    h.data.recovery.push(a);
    batch={stop:false,reversing:true};startClock(a,n);a.details=[];stop.hidden=false;stop.textContent='停止撤销';
    try{
      for(let i=n;i>0;i--){
        await guardBatch();
        if(location.href!==h.url||i!==remaining(h))throw Error('页面或撤销顺序变化');
        if(document.hidden||!document.hasFocus())throw Error('请保持 ESPN 窗口在前台，再点撤销整批');
        const j=h.jobs[i-1],prev=records[0],key=liveKey();
        const detail={key:j.key,scope:j.scope,step:i,action:h.data.steps[i-1].action,verified:false};
        a.details.push(detail);
        progress.textContent='整批撤销 '+(n-i+1)+' / '+n+' · '+j.key;
        if(key===h.keys[i-1]&&h.retry===j){
          const verify=()=>{
            if(location.href!==h.url||liveKey()!==key)throw Error('页面已变化');
            if(!j.toggle){
              const f=j.unitEdit?liveInput(readUnit(j)):locateLive(j,j.from,true);
              if(!f?.validity.valid)throw Error('请手动核对 '+j.key+' 分值后点击空白处再重试');
            }
          };
          verify();await new Promise(resolve=>setTimeout(resolve,3000));verify();
          detail.status='已重新核对原值';
          records.unshift({kind:'重新核对',key:j.key+' / '+j.scope,from:j.to,to:j.from,status:'已撤销 · 原值校验通过',samples:[]});drawLog();
        }else{
          if(key!==h.keys[i])throw Error('页面或分值已变化，请核对手动修改');
          if(j.unitEdit)await applyUnit(j,true);
          else if(j.toggle)await applyToggle(j,true);
          else{
            const f=locateLive(j,j.to,true);
            await applyScore(j,true,preflight(f,j.original,j.from).implicit);
          }
          const rec=records[0];
          detail.status=prev===rec?$('#editStatus').textContent:rec.status;
          if(rec&&prev!==rec){
            h.retry=j;
            detail.samples=rec.samples;detail.events=rec.events;
          }
          if(location.href!==h.url||!rec||prev===rec||!rec.status.startsWith('已撤销')||/待核验|失败/.test(rec.status)||liveKey()!==h.keys[i-1])
            throw Error(j.key+' 未确认恢复 · '+detail.status+'。保留本步，请核对原页');
        }
        if(undoLog[undoLog.length-1]!==j)throw Error('撤销顺序变化');
        undoLog.pop();h.retry=null;detail.verified=true;
        a.restored++;markProgress(a.restored);
      }
      a.result='整批撤销完成 · 恢复 '+n+' 步 · 与批次开始前一致，脚本未提交';
    }catch(err){a.result='撤销停止 · 已核对 '+a.restored+' / '+n+' 步 · '+err.message;}
    finally{
      a.remaining=remaining(h);h.data.rollbackStatus=a.result;
      endClock();batch=null;stop.hidden=true;
      if(location.href===h.url){progress.textContent=a.result;noteEdit('');refreshUndo();if(report)run();showOutcome(a.result);}
    }
  }
  async function executeBatch({list,seed,url,snapshot}){
    if(busy||batch||!list.length)return;
    const data={id:batches.length+1,name:seed.meta?.name||'未命名种子',at:new Date().toISOString(),done:0,steps:[],recovery:[],result:'执行中',
      plan:list.map(e=>({key:e.key,scope:e.scope,actions:actionPlan(e),actualSteps:0,before:describeRule(e.left),target:describeRule(e.right),status:'未执行'}))};
    const history={url,offset:undoLog.length,keys:[snapshot],jobs:[],data};
    batches.push(history);
    batch={stop:false,history};startClock(data,list.length);
    const stop=$('#batchStop'),progress=$('#batchProgress');
    stop.hidden=false;stop.textContent='停止后续操作';
    let done=0,steps=0;
    try{
      if(url!==location.href||seed!==importedSeed||$('#diffPane').hidden)throw Error('页面或种子已变化');
      run();
      if(!report||pageKey()!==snapshot||currentSnapshot.hidden||currentSnapshot.folds||extraControls)throw Error('页面已变化，请重新预览');
      for(const e of list){
        const now=report.entries.find(x=>x.key===e.key&&x.group===e.group&&x.scope===e.scope);
        if(!now||!eligible(now)||stateKey(now.left)!==stateKey(e.left))throw Error(e.key+' 已变化或不可写');
      }
      data.segments=[];
      for(const e of list){
        if(done && done%10===0){
          const checkpoint={completed:done,next:e.key,at:new Date().toISOString(),verified:false};
          data.segments.push(checkpoint);
          const same=report.entries.filter(x=>x.type==='相同').length;
          const review=report.entries.filter(x=>['仅当前','仅种子','需核对'].includes(x.type)).length;
          checkpoint.steps=data.steps.length;
          checkpoint.remaining=report.entries.length-same-review;
          $("#diffTotals").textContent='首次差异 '+baseline+' · 剩余差异 '+checkpoint.remaining+' · 相同 '+same+' · 需核对 '+review+' · 位置模式冲突 '+report.modes.length+' 组';
          if(liveKey()!==history.keys[history.keys.length-1])throw Error('分段核对发现页面变化');
          progress.textContent='分段核对 · 已完成 '+done+' / '+list.length+' 项 · 记录 '+data.steps.length+' 步 · 下一项 '+e.key+' / '+e.scope+' · 请核对后继续或停止';
          pauseFor('分段核对 '+done+' 项');
          await guardBatch();
          if(seed!==importedSeed)throw Error('种子已变化');
          checkpoint.verified=true;
        }
        if(batch.stop)throw Error('用户已停止');
        progress.textContent='正在执行 '+(done+1)+' / '+list.length+' · '+e.key+' / '+e.scope;
        data.plan[done].status='未完成，请核对';
        const n=await applyChain({e,seed,url,bulk:true});
        if(!Number.isInteger(n))throw Error($('#editStatus').textContent);
        data.plan[done].status='已匹配';done++;data.done=done;steps+=n;markProgress(done);
      }
      if(liveKey()!==history.keys[history.keys.length-1]||!list.every(e=>report.entries.some(x=>x.key===e.key&&x.group===e.group&&x.scope===e.scope&&x.type==='相同')))throw Error('最终核对未通过');
      data.finalVerified=true;
      data.result='已完成';data.remaining=migration();
      progress.textContent='上次批量完成 · '+done+' 项，'+steps+' 步 · 页面回读通过，脚本未提交';
    }catch(err){
      data.result='停止';data.reason=err.message;
      progress.textContent='批量停止 · 完成 '+done+' / '+list.length+' 项 · 可撤销 '+data.steps.length+' 步，未自动回退。';
      noteEdit(err.message);
    }finally{
      endClock();batch=null;stop.hidden=true;
      if(report&&seed===importedSeed&&url===location.href){run();showOutcome(progress.textContent,data.reason);}
      refreshUndo();
    }
  }
  function renderRows(){
    dismiss();
    if(!report)return;
    const root=$('#diffRows'),type=$('#diffType').value,group=$('#diffGroup').value;
    root.textContent='';root.scrollTop=0;
    const selected=report.entries.filter(e=>(!group||e.group===group)&&
      (type==='all'||(type==='diff'?e.type!=='相同':type===e.type)));
    batchMenu(selected);
    $('#diffCount').textContent='显示 '+selected.length+' 项 · 每项只统计一次';
    if(!selected.length)addText(root,'p',report.modes.length?'本筛选无匹配项，位置模式冲突请查看上方分组。':'当前筛选没有匹配项，可切换至全部可比规则。');
    for(const e of selected){
      const row=addText(root,'article','');
      addText(row,'small',e.group+' · '+e.scope+' ｜ '+e.type,e.type==='相同'?'':'warn');
      addText(row,'b',labels.get(e.key)||e.left?.name||'未知项');
      if(e.changes.length)addText(row,'small',e.changes.join(' · '));
      addText(row,'div','当前　'+describeRule(e.left));
      addText(row,'div','种子　'+describeRule(e.right),'desired');offer(row,e);
    }
  }
  function compareNow(){
    clearDiff();
    if(!importedSeed||!currentSnapshot?.rules.length){
      $('#diffTotals').textContent=!importedSeed?'请先导入种子':'请展开 ESPN 计分区后重新读取';
      return;
    }
    report=compareScoring(currentSnapshot,importedSeed);
    const modes=report.modes;
    const deferred=report.entries.filter(e=>modes.some(m=>m.group===e.group));
    const entries=report.entries.filter(e=>!modes.some(m=>m.group===e.group));
    const same=entries.filter(e=>e.type==='相同').length;
    const review=entries.filter(e=>['仅当前','仅种子','需核对'].includes(e.type)).length;
    const changed=entries.length-same-review;
    report.entries=entries;renderMigration();
    if(baseline===null)baseline=changed;
    $('#targetName').textContent='目标种子名称 ｜ '+(importedSeed.meta?.name||'未命名种子');
    $('#diffTotals').textContent='首次差异 '+baseline+' · 剩余差异 '+changed+' · 相同 '+same+' · 需核对 '+review+' · 位置模式冲突 '+modes.length+' 组';
    const coverage=s=>'隐藏 '+s.hidden+' / 疑似折叠 '+s.folds;
    $('#scopeNote').textContent='仅比较已读取的配置。单侧缺项不表示停用。当前 '+coverage(currentSnapshot)+'，种子 '+coverage(importedSeed)+'。';
    for(const m of modes)addText($('#modeChanges'),'p',m.group+' 位置模式 · '+(m.left.join(' / ')||'未读取')+' → '+(m.right.join(' / ')||'未读取'),'warn');
    for(const m of modes){
      const l=currentSnapshot.rules.filter(r=>r.group===m.group),r=importedSeed.rules.filter(r=>r.group===m.group);
      const summary=rows=>[...new Set(rows.map(x=>x.scope))].map(k=>k+' × '+rows.filter(x=>x.scope===k).length).join('，');
      const more=addText($('#modeChanges'),'details','');
      addText(more,'summary',m.group+' 暂缓比较 · 当前 '+l.length+' 行 / 种子 '+r.length+' 行');
      addText(more,'small','当前 '+summary(l)+' ｜ 种子 '+summary(r));
      for(const e of deferred.filter(x=>x.group===m.group))addText(more,'small',(e.key||'未识别')+' / '+e.scope+' · 当前 '+describeRule(e.left)+' → 种子 '+describeRule(e.right));
      const ctrl=positionBoxes.get(currentSnapshot.modes.find(x=>x.group===m.group));
      addText($('#modeChanges'),'small','该组暂停写入。请备份后在 ESPN 手动匹配位置模式，展开全部位置并重新读取。');
      if(ctrl?.isConnected){
        const btn=addText($('#modeChanges'),'button','定位 '+m.group+' 位置控件','soft');
        btn.type='button';btn.onclick=()=>{ctrl.scrollIntoView({block:'center'});ctrl.focus({preventScroll:true});};
      }
    }
    $('#canFill').textContent='可填分 '+entries.filter(e=>{
      if(reason(e,modes))return false;
      try{preflight(liveInput(e.left),String(e.right.points),e.right.points);return true;}catch{return false;}
    }).length+' 项 · 可切换 '+entries.filter(e=>!toggleProblem(e,modes)).length+' 项 · 可调计量 '+entries.filter(e=>unitJob(e)).length+' 项 · 可连续应用单条规则 '+entries.filter(chainOK).length+' 项，脚本不提交。仅限测试联盟。';
    const t=$('#diffType'),g=$('#diffGroup');
    t.add(new Option('变化与待确认 '+(changed+review),'diff'));
    t.add(new Option('全部可比规则 '+entries.length,'all'));
    for(const k of ['启用','停用','修改','停用项调整','仅当前','仅种子','需核对','相同']){
      const n=entries.filter(e=>e.type===k).length;
      if(n)t.add(new Option(k+' '+n,k));
    }
    g.add(new Option('全部分类',''));
    for(const k of new Set(entries.map(e=>e.group)))g.add(new Option(k,k));
    renderRows();
  }
  $('#diffType').onchange=$('#diffGroup').onchange=()=>{dismiss();renderRows();};
  function openDiff(){
    if(busy)return;
    if(!importedSeed){switchMode(true);$('#message').textContent='请先导入一份种子，再查看差异。';return;}
    switchMode('compare');run();$('section').scrollTop=0;
  }
  $('#diffTab').onclick=$('#compareButton').onclick=openDiff;
  function switchMode(receive){
    stopManual();
    dismiss();
    const diff=receive==='compare';
    if(!batch)guide(diff?'02　核对目标联盟与差异':receive?'01　导入目标配置':'导出当前配置',diff?'先备份，再选择要改的规则。停用项需要单独勾选。':receive?'选择 JSON 或 TXT 即可预览。拖动标题可避开原页内容。':'先展开计分组并重新读取，再生成种子。');
    $('#diffPane').hidden=!diff;
    $('#diffTab').setAttribute('aria-pressed',String(diff));
    if(diff){
      $('#send').hidden=$('#receive').hidden=true;
      $('#sendTab').setAttribute('aria-pressed','false');$('#receiveTab').setAttribute('aria-pressed','false');return;
    }
    $('#send').hidden=receive;$('#receive').hidden=!receive;
    $('#sendTab').setAttribute('aria-pressed',String(!receive));
    $('#receiveTab').setAttribute('aria-pressed',String(receive));
  }
  $('#sendTab').onclick=()=>{switchMode(false);$('section').scrollTop=0;};
  $('#receiveTab').onclick=()=>{switchMode(true);shelfAction(renderShelf);$('section').scrollTop=0;};
  function discard(clear=false){
    resetFiles();$('#baseLocal').value='';
    if(!batch)$('#batchProgress').textContent='';
    baseline=null;stopManual();clearDiff();requestId++;importedSeed=null;$('#received').hidden=true;
    $('#incoming').textContent='';$('#message').textContent='';
    $('#parse').disabled=false;$('#sourceFile').value='';
    if(clear)$('#paste').value='';
  }
  $('#clear').onclick=()=>discard(true);
  $('#paste').oninput=()=>discard();
  const labels=new Map(dictionary.map(d=>[d.key,d.label]));
  function showRules(){
    const list=$('#incoming');list.textContent='';
    if(!importedSeed)return;
    const g=$('#categories').value;
    for(const r of importedSeed.rules){
      if(g&&g!==r.group)continue;
      const row=document.createElement('article');
      const title=document.createElement('b');
      title.textContent=r.group+' · '+labels.get(r.key);
      row.append(title,(r.enabled?'已启用':'已停用')+' ｜ '+r.points+' 分 / '+r.per+' '+r.unit+' ｜ '+r.scope);
      if(r.condition){
        const el=document.createElement('small'),c=r.condition;
        el.textContent=c.metric+' · '+(c.min??'−∞')+' 至 '+(c.max??'∞')+' · '+c.period;row.append(el);
      }
      list.append(row);
    }
  }
  $('#categories').onchange=showRules;
  async function receive(file){
    discard(!!file);const ticket=requestId;
    $('#parse').disabled=true;$('#message').textContent='正在本地校验…';
    try{
      const seed=file?await importer.readFile(file):await importer.parse($('#paste').value,$('#paste').value.trim().startsWith('{')?'json':'txt');
      if(requestId!==ticket)return;
      importedSeed=seed;
      $('#shareIncoming').open=false;
      for(const e of all(ui,'.shareBox .feedback'))e.textContent='';
      for(const e of all(ui,'.shareBox textarea')){e.hidden=true;e.value=''}
      const groups=new Set(seed.rules.map(r=>r.group)),on=seed.rules.filter(r=>r.enabled).length;
      $('#message').textContent=(file?/\.json$/i.test(file.name):$('#paste').value.trim().startsWith('{'))?'JSON 结构校验通过 · 无独立校验码':'种子校验码与结构校验通过';
      $('#seedName').textContent=seed.meta?.name||'未命名种子';
      $('#seedDesc').textContent=seed.meta?.description||'';
      $('#totals').textContent='ESPN NFL · V1 ｜ '+seed.rules.length+' 项 · 启用 '+on+' · 停用 '+(seed.rules.length-on)+' · '+groups.size+' 类';
      $('#coverage').textContent='来源为可见快照 · 隐藏 '+seed.hidden+' · 疑似折叠 '+seed.folds+'。缺项不代表停用。';
      $('#positions').textContent=seed.modes.map(m=>m.group+' · '+m.value).join(' / ');
      const menu=$('#categories');menu.textContent='';menu.add(new Option('全部导入规则',''));
      for(const g of groups)menu.add(new Option(g+' · '+seed.rules.filter(r=>r.group===g).length,g));
      showRules();$('#received').hidden=false;if(currentSnapshot?.rules.length&&!batch&&!busy)openDiff();
    }catch(e){if(ticket===requestId){$('#message').textContent='导入失败 · '+e.message;guide('文件无法导入','请使用 JFFL 种子或备份，检查文件是否完整。批量报告不能作为种子。','bad');panel.scrollTop=0;}}
    finally{if(ticket===requestId)$('#parse').disabled=false;}
  }
  $('#parse').onclick=()=>receive(null);
  $('#sourceFile').onchange=e=>{const file=e.target.files[0];if(file)return receive(file);};

  let generation=0,seedJSON='';
  function resetSeed(){
    generation++;$('#make').dataset.busy='0';seedJSON='';$('#token').value='';$('#output').hidden=true;
    $('#status').textContent='';$('#status').className='';$('#make').disabled=false;
  }
  $('#make').onclick=async()=>{
    run();
    if($('#make').disabled)return;
    const current=generation;
    $('#make').disabled=true;$('#make').dataset.busy='1';
    try{
      const data={...currentSnapshot};
      const name=tidy($('#title').value),description=tidy($('#desc').value);
      if(name||description)data.meta={name,description};
      const compressed=typeof CompressionStream!=='undefined'&&typeof DecompressionStream!=='undefined';
      const token=compressed?await codec.encode(data):'';
      const restored=await importer.parse(compressed?token:JSON.stringify(codec.normalize(data)),compressed?'txt':'json');
      $('#token').hidden=$('#txt').hidden=!compressed;
      if(current!==generation)return;
      if(JSON.stringify(restored)!==JSON.stringify(codec.normalize(data)))throw Error('还原结果不一致');
      seedJSON=JSON.stringify(restored,null,2);
      $('#filename').textContent=compressed?'也可下载 TXT 分享种子码。':'当前浏览器不支持压缩，请下载 JSON。';
      $('#token').value=token;$('#output').hidden=false;
      $('#shareMade .feedback').textContent='';$('#shareMade textarea').hidden=true;$('#status').textContent='V1 往返校验通过 · '+restored.rules.length+' 项 · 启用 '+restored.rules.filter(r=>r.enabled).length+' · '+(compressed?token.length+' 字符 · ':'')+$('#alert').textContent+'。仅含本次可见规则。';
    }catch(e){if(current===generation){$('#status').className='error';$('#status').textContent='生成失败 · '+e.message;}}
    finally{if(current===generation){$('#make').disabled=false;$('#make').dataset.busy='0';}}
  };
  for(const el of [$('#title'),$('#desc')])el.oninput=()=>{if(seedJSON||$('#token').value||$('#make').dataset.busy==='1')resetSeed();};
  $('#tech').onchange=()=>{$('#list').classList.toggle('tech',$('#tech').checked);$('#preview').open=true;};
  $('#copy').onclick=async()=>{
    const t=$('#token');t.select();
    try{await navigator.clipboard.writeText(t.value);$('#copy').textContent='已复制';}
    catch{$('#copy').textContent='请按 Ctrl+C';}
    setTimeout(()=>$('#copy').textContent='复制种子',2000);
  };
  for(const ext of ['txt','json'])$('#'+ext).onclick=()=>{
    if(!seedJSON)return;
    const a=document.createElement('a');
    const url=URL.createObjectURL(new Blob([ext==='txt'?$('#token').value:seedJSON],{type:ext==='txt'?'text/plain':'application/json'}));
    a.href=url;a.download=fileBase()+ext;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
  };
  function close(){ fold(false);refreshUndo();discard(true);switchMode(false);currentSnapshot=null;resetSeed();$('#preview').open=false;$('#advanced').open=false;$('#mark').hidden=true;clearTimeout(locatorTimer);$('#title').value='';$('#desc').value='';$('#locators').textContent='';$('#alert').textContent='';$('#make').disabled=true; $('section').hidden=true;$('#open').hidden=false;$('#list').textContent='';$('#group').textContent='';$('#filtered').textContent='';$('#only').value='';$('#raw').value='';$('details').open=false; }
  function filter(){
    const v=$('#only').value;
    let n=0;
    for(const a of all(ui,'article')){
      const skip=v==='review'?!a.dataset.issue:v==='missing'?a.dataset.mapped==='1':v==='infer'?a.dataset.inferred!=='1':!!v && v!==a.dataset.enabled;
      a.hidden=skip||!!($('#group').value && $('#group').value!==a.dataset.group);
      if(!a.hidden)n++;
    }
    $('#filtered').textContent='  显示 '+n+' 行';
  }
  function run(){
    if(batch&&currentSnapshot&&importedSeed&&location.href===batch.url){
      const root=locate();if(root){
        const v=scan(root);extraControls=v.extraMenus.length;
        currentSnapshot={...currentSnapshot,modes:v.modes,hidden:v.hidden,folds:v.folds,rules:v.results};
        report=compareScoring(currentSnapshot,importedSeed);
        report.entries=report.entries.filter(e=>!report.modes.some(m=>m.group===e.group));
        return;
      }
    }
    stopManual();previewURL=location.href;refreshUndo();
    clearDiff();currentSnapshot=null;
    resetSeed();clearTimeout(locatorTimer);$('#mark').hidden=true;$('#locators').textContent='';$('#alert').textContent='';
    const area=locate();
    if(!area){
      close();
      if(settingsPage()){
        $('#open').hidden=true;$('section').hidden=false;
        $('#summary').textContent='脚本已启动 · 等待计分区';
        $('#note').textContent='请选择 Scoring，展开 Passing 或 Rushing 后点击重新读取。';
      }
      return;
    }
    $('#open').hidden=true;$('section').hidden=false;
    const list=$('#list');list.textContent='';
    try{
      $('#raw').value='';
      const {results,hidden,folds,modes,extraMenus}=scan(area);extraControls=extraMenus.length;
      const on=results.filter(r=>r.enabled===true).length, off=results.filter(r=>r.enabled===false).length;
      currentSnapshot={format:'JFFL-Scoring',schemaVersion:1,dictionaryVersion:'0.2.1',source:'ESPN',sport:'NFL',coverage:'partial',modes,hidden,folds,rules:results};$('#raw').value=JSON.stringify(currentSnapshot,null,2);
      const g=$('#group'),old=g.value;
      g.textContent='';g.add(new Option('全部分类',''));
      for(const key of new Set(results.map(r=>r.group))){
        const rows=results.filter(r=>r.group===key);
        g.add(new Option(key+' · 启用 '+rows.filter(r=>r.enabled).length+'/'+rows.length,key));
      }
      if(Array.from(g.options).some(o=>o.value===old))g.value=old;
      const trouble=results.filter(r=>r.issues.length).length;
      $('#summary').textContent='';
      for(const [n,t] of [[results.length,'规则'],[on,'启用'],[off,'停用'],[new Set(results.map(r=>r.group)).size,'分类']]){
        const cell=document.createElement('span'),label=document.createElement('small');
        cell.textContent=n;label.textContent=t;cell.append(label);$('#summary').append(cell);
      }
      diagnostics(area,results,hidden,folds);
      if(extraMenus.length)$('#alert').textContent+=' · 未纳入独立下拉框 '+extraMenus.length+' 处，请核对 '+extraMenus.join(' / ');
      $('#note').textContent='已映射 '+results.filter(r=>r.key).length+' · 未知状态 '+(results.length-on-off)+' · 位置设置 '+modes.length+' 处 · 隐藏候选 '+hidden+' 行 · 疑似折叠 '+folds+' 处。'+
        (results.length?'映射与待核对可重叠。只统计可见行。请展开各组后重读。':'请进入 Scoring → Edit 并展开分类。若仍为 0，可能是页面结构未适配。')+' 读取时不改动';
      results.forEach((r,i)=>{
        const a=document.createElement('article');
        const put=(tag,value,cls='')=>{const el=document.createElement(tag);el.className=cls;el.textContent=value;a.append(el);};
        put('small',(i+1)+' / '+r.group);put('b',r.name);
        a.dataset.enabled=String(r.enabled);a.dataset.group=r.group;a.dataset.mapped=r.key?'1':'0';a.dataset.inferred=r.via==='inferred'?'1':'0';
        put('div',(r.enabled===null?'状态未知':r.enabled?'已启用':'已停用')+' ｜ '+(r.points??'—')+' 分'+(r.scope==='UNSPECIFIED'?'':' ｜ '+r.scope)+(r.per>1?' · 每 '+r.per+' 单位':'')+(r.locked?' · 锁定':''));
        put('small',(r.key||'未映射')+' · '+(r.stat||'无旧键')+' · '+r.unit+' × '+(r.per??'?')+(r.condition?' · '+r.condition.metric+' '+(r.condition.min??'…')+'–'+(r.condition.max??'∞'):''),'technical');
        if(r.options.length)put('small','选项 '+r.options.join(' / '),'technical');
        if(r.issues.length){a.dataset.issue='1';put('small',r.issues.join(' · '),'warn');}
        list.append(a);
      });
      filter();list.scrollTop=0;if(!$('#diffPane').hidden)compareNow();
    }catch{
      $('#make').disabled=true;$('#diffTotals').textContent='读取未完成，请重新读取';$('#summary').textContent='读取未完成';$('#note').textContent='页面结构可能已变化。请展开计分区并重新读取。';list.textContent='';
    }
  }
  const shelfKey='jffl.seed.shelf.v1';
  let shelfCache='[]',sessionOnly=false;
  function notifyShelf(t){$('#shelfStatus').textContent=t}
  function readShelf(){
    let raw;
    try{raw=localStorage.getItem(shelfKey)||'[]';sessionOnly=false}
    catch{raw=shelfCache;sessionOnly=true}
    let arr;
    try{
      arr=JSON.parse(raw);
      if(!Array.isArray(arr)||arr.length>30)throw Error();
      return arr.map(x=>{
        if(!Number.isSafeInteger(x.at)||typeof x.star!=='boolean')throw Error();
        return {at:x.at,star:x.star,seed:codec.normalize(x.seed)};
      });
    }catch{throw Error('种子库数据异常，已保留原内容。请使用 JSON 文件。')}
  }
  function writeShelf(rows){
    const raw=JSON.stringify(rows);
    if(sessionOnly)shelfCache=raw;
    else try{localStorage.setItem(shelfKey,raw)}catch{throw Error('浏览器存储不足或禁止保存，请下载 JSON。')}
  }
  function shelfAction(fn){
    if(batch||busy)return;
    try{fn()}catch(e){notifyShelf(e.message)}
  }
  function seedTitle(s){return s.meta?.name||'未命名种子'}
  function brief(s){
    return [seedTitle(s),'ESPN NFL · '+s.rules.length+' 项 · 启用 '+s.rules.filter(x=>x.enabled).length+' 项',
    s.meta?.description,'隐藏 '+s.hidden+' · 疑似折叠 '+s.folds+' · 仅含已读取规则','请用 JFFL 导入随附的 JSON 或种子码，先备份并核对。'].filter(Boolean).join('\n');
  }
  function shareBox(after,seed,save){
    const box=document.createElement('div');box.className='shareBox';after.append(box);
    const msg=addText(box,'small','', 'feedback');msg.setAttribute('role','status');
    const manual=document.createElement('textarea');manual.hidden=true;manual.readOnly=true;manual.setAttribute('aria-label','手动复制内容');box.append(manual);
    function action(label,fn,primary=false){
      const b=addText(box,'button',label,primary?'':'soft');b.type='button';
      b.onclick=async()=>{
        if(batch||busy)return;
        manual.hidden=true;msg.textContent='';
        try{const s=codec.normalize(seed());await fn(s,b)}
        catch(e){msg.textContent='未完成 · '+e.message}
      };return b;
    }
    async function copy(t,label){
      try{await navigator.clipboard.writeText(t);msg.textContent=label+'已复制'}
      catch{manual.value=t;manual.hidden=false;manual.focus();manual.select();msg.textContent='已选中'+label+'，请按 Ctrl+C 或 ⌘C'}
    }
    if(save)action('收藏到种子库',s=>{
      const rows=readShelf();
      if(rows.some(x=>JSON.stringify(x.seed)===JSON.stringify(s))){msg.textContent='种子库已有相同内容';return}
      if(rows.length>=30)throw Error('已收藏 30 份，请先导出并移除不需要的种子');
      rows.unshift({seed:s,star:false,at:Date.now()});writeShelf(rows);renderShelf();
      msg.textContent=sessionOnly?'仅本页暂存，关闭前请下载 JSON':'已收藏 · 在导入页的种子库中管理';
    },true);
    action('复制种子码',async s=>{
      if(typeof CompressionStream==='undefined'||typeof DecompressionStream==='undefined')throw Error('当前浏览器不支持压缩，请分享 JSON');
      const token=await codec.encode(s);
      if(JSON.stringify(await codec.decode(token))!==JSON.stringify(s))throw Error('往返校验失败');
      await copy(token,'可导入的种子码');
    });
    action('复制简介',s=>copy(brief(s),'简介（不含配置）'));
    action('下载 JSON',s=>{saveLocal(s,'JFFL-'+seedTitle(s).replace(/[^a-zA-Z0-9一-龥_-]/g,'_'));msg.textContent='已请求下载，分享前请核对名称和说明'});
    return action;
  }
  function renderShelf(){
    const root=$('#shelfRows');root.textContent='';
    const rows=readShelf(),query=tidy($('#shelfSearch').value).toLowerCase();
    $('#shelfLabel').textContent='我的种子库 · '+rows.length+' / 30'+(sessionOnly?' · 仅本页':'');
    const list=rows.filter(x=>(seedTitle(x.seed)+' '+(x.seed.meta?.description||'')).toLowerCase().includes(query)).sort((a,b)=>Number(b.star)-Number(a.star)||b.at-a.at);
    if(!list.length)addText(root,'small',query?'没有匹配的种子':'导入或生成后，点击「收藏到种子库」。');
    for(const row of list){
      const s=row.seed,card=addText(root,'div','','seedCard');
      addText(card,'b',(row.star?'★ ':'')+seedTitle(s));
      addText(card,'small',new Date(row.at).toLocaleString()+' · '+s.rules.length+' 项 · 启用 '+s.rules.filter(x=>x.enabled).length);
      if(s.meta?.description)addText(card,'small',s.meta.description);
      function mutate(fn){
        const fresh=readShelf(),i=fresh.findIndex(x=>JSON.stringify(x)===JSON.stringify(row));
        if(i<0)throw Error('列表已变化，请重新打开种子库');
        fn(fresh,i);writeShelf(fresh);renderShelf();
      }
      const use=addText(card,'button','载入并核对');use.type='button';
      use.onclick=async()=>{if(batch||busy)return;await receive(new File([JSON.stringify(s)],'library.json',{type:'application/json'}))};
      const action=shareBox(card,()=>s,false);
      action(row.star?'取消置顶':'置顶',()=>mutate((a,i)=>a[i].star=!a[i].star));
      const edit=addText(card,'div','');edit.hidden=true;
      action('编辑资料',()=>{
        edit.hidden=false;edit.textContent='';
        const name=document.createElement('input'),desc=document.createElement('textarea');
        name.value=seedTitle(s);name.maxLength=60;desc.value=s.meta?.description||'';desc.maxLength=180;
        name.placeholder='种子名称';desc.placeholder='分享时可见的说明';edit.append(name,desc);
        addText(edit,'button','保存资料').onclick=()=>shelfAction(()=>{
          if(!tidy(name.value))throw Error('请填写种子名称');
          mutate((a,i)=>{a[i].seed.meta={name:tidy(name.value),description:tidy(desc.value)};
            if(a.some((x,j)=>j!==i&&JSON.stringify(x.seed)===JSON.stringify(a[i].seed)))throw Error('已有相同种子')});
          notifyShelf('已更新库内资料，当前预览不变。');
        });
        addText(edit,'button','取消','soft').onclick=()=>edit.hidden=true;
      });
      action('移除',()=>{
        edit.hidden=false;edit.textContent='仅移除本地收藏，确认移除「'+seedTitle(s)+'」？';
        addText(edit,'button','确认移除','danger').onclick=()=>shelfAction(()=>{mutate((a,i)=>a.splice(i,1));notifyShelf('已移除本地收藏')});
        addText(edit,'button','取消','soft').onclick=()=>edit.hidden=true;
      });
    }
  }
  $('#shelf').ontoggle=()=>{if($('#shelf').open)shelfAction(renderShelf)};
  $('#shelfSearch').oninput=()=>shelfAction(renderShelf);
  shareBox($('#shareIncoming'),()=>importedSeed,true);
  shareBox($('#shareMade'),()=>JSON.parse(seedJSON),true);
  shelfAction(renderShelf);

  $('#open').onclick=()=>{switchMode(true);run();fit();$('section').scrollTop=0;};$('#again').onclick=run;$('#close').onclick=close;$('#only').onchange=filter;$('#group').onchange=filter;
  ui.addEventListener('keydown',e=>{if(e.key==='Escape'){if(batch)batch.stop=true;else close();}});
  let url='',area=null;
  function sync(){
    const next=settingsPage()?document.body:locate();
    if(url!==location.href || next!==area){close();url=location.href;area=next;}
    if(next && !host.isConnected)document.body.append(host);
    if(!next && host.isConnected)host.remove();
  }
  sync();
  if(typeof GM_registerMenuCommand==='function'){
    GM_registerMenuCommand('JFFL · 打开计分检查',()=>{
      sync();
      if(host.isConnected)run();
      else alert('请打开 ESPN 的 League Settings → Scoring。');
    });
  }
  // ESPN navigation may replace the form without a full page load.
  let timer;
  new MutationObserver(()=>{if(!timer)timer=setTimeout(()=>{timer=null;sync();},450);})
    .observe(document.body,{subtree:true,childList:true});
  window.addEventListener('popstate',sync);
  window.addEventListener('hashchange',sync);
})();
