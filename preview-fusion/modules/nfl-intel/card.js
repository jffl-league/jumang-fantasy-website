if (!customElements.get('jffl-nfl-intel')) {
  customElements.define('jffl-nfl-intel', class extends HTMLElement {
    constructor() {
      super();
      const root = this.attachShadow({mode:'open'});
      root.innerHTML = `
        <link rel="stylesheet">
        <section aria-label="个人情报站资料">
          <small>JFFL · MANAGER TOOLS</small>
          <h3>ESPN NFL 个人范特西本地情报站</h3>
          <p>跟随搭建指南，在自己的电脑上建立 ESPN NFL 范特西情报站。结合联盟计分规则和每周数据，让 AI 比较首发与替补的表现，分析本周对阵，筛选自由市场中值得补强的球员。</p>
          <div><a download="ESPN-NFL-Guide.md">下载搭建指南 MD</a>
          <a download="ESPN-NFL-Overview.webp">下载架构长图 WebP</a></div>
        </section>`;
      root.querySelector('link').href = new URL('card.css', import.meta.url).href;
      for (const a of root.querySelectorAll('a')) a.href = new URL(a.download, import.meta.url).href;
    }
  });
}
