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
          <p>用 AI 在自己的电脑上搭建情报站，分析阵容、对阵与自由市场。资料由李哥提供。</p>
          <div><a download="ESPN-NFL-Guide.md">下载搭建指南 MD</a>
          <a download="ESPN-NFL-Overview.webp">下载架构长图 WebP</a></div>
        </section>`;
      root.querySelector('link').href = new URL('card.css', import.meta.url).href;
      for (const a of root.querySelectorAll('a')) a.href = new URL(a.download, import.meta.url).href;
    }
  });
}
