/* PWA service worker registration and install button state controller. */
(function (root) {
  'use strict';

  const IN_APP_WEBVIEW_RE = /MicroMessenger|Weibo|QQ\/|FBAN|FBAV|Line\/|DingTalk|Lark/i;
  const IOS_NON_SAFARI_RE =
    /CriOS|FxiOS|EdgiOS|OPiOS|DuckDuckGo|MicroMessenger|Weibo|QQ\/|FBAN|FBAV/i;

  // Each step alternates plain text (even index) and <strong> emphasis (odd index).
  const INSTALL_GUIDES = {
    ios: {
      title: '安装 JFFL 桌面应用 · iOS Safari',
      intro: '在 Safari 中按以下两步操作，即可将巨蟒联盟添加到主屏幕（像独立 App 一样全屏打开）：',
      steps: [
        ['点击浏览器底部工具栏的', '分享按钮（方框带向上箭头 ⬆）'],
        ['向下滑动并点击', '「添加到主屏幕」', '，再点击右上角', '「添加」'],
      ],
      note: '从主屏幕图标启动后，页面会自动隐藏安装入口。',
    },
    'ios-chrome': {
      title: '安装 JFFL 桌面应用 · iOS Chrome',
      intro: '在 Chrome 中按以下两步操作，即可将巨蟒联盟添加到主屏幕：',
      steps: [
        ['点击右上角地址栏旁的', '分享按钮（方框带向上箭头 ⬆）'],
        ['向下滑动并点击', '「添加到主屏幕」', '，再点击右上角', '「添加」'],
      ],
      note: '需 iOS 16.4 及以上系统；从主屏幕图标启动后，页面会自动隐藏安装入口。',
    },
    'macos-safari': {
      title: '安装 JFFL 桌面应用 · macOS Safari',
      intro: '在 macOS Safari 中可一键将巨蟒联盟添加到程序坞（独立窗口打开）：',
      steps: [
        ['点击顶部菜单栏', '「文件」→「添加到程序坞…」'],
        ['或点击地址栏右侧的', '分享按钮 ⬆', '，选择', '「添加到程序坞」'],
      ],
      note: '支持 macOS Sonoma 14 及以上系统；从程序坞图标启动后，页面会自动隐藏安装入口。',
    },
    'android-chrome': {
      title: '安装 JFFL 应用 · Android Chrome',
      intro: '如浏览器未自动弹出安装确认，可通过右上角菜单手动添加到桌面：',
      steps: [
        ['点击浏览器右上角', '更多菜单（⋮）'],
        ['选择', '「安装应用」', '或', '「添加到主屏幕」', '并确认'],
      ],
      note: '提示：无痕模式、已安装过或刚关闭过安装提示时，系统不会弹出原生安装窗口。',
    },
    'desktop-chrome': {
      title: '安装 JFFL 桌面应用 · Chrome / Edge',
      intro: '如未自动弹出安装窗口，可通过浏览器自带入口一键安装到桌面：',
      steps: [
        ['点击地址栏右侧的', '安装图标（显示器带向下箭头）'],
        [
          '或点击右上角菜单',
          '（⋮）→「投放、保存和分享」→「安装页面为应用…」',
          '（Edge 为「应用 → 将此站点作为应用安装」）',
        ],
      ],
      note: '提示：无痕模式、之前关闭过安装提示（冷却期）或已安装过时，系统不会自动弹出原生确认框。',
    },
  };

  function getEnvMeta(env) {
    const target = env || (typeof window !== 'undefined' ? window : null);
    if (!target) return null;
    const nav = target.navigator || {};
    return {
      target,
      ua: String(target.userAgent || nav.userAgent || ''),
      platform: String(target.platform || nav.platform || ''),
      maxTouchPoints: Number(
        target.maxTouchPoints !== undefined ? target.maxTouchPoints : nav.maxTouchPoints || 0
      ),
    };
  }

  function isStandalone(env) {
    const target = env || (typeof window !== 'undefined' ? window : null);
    if (!target) return false;
    const nav = target.navigator || {};
    if (nav.standalone === true || target.standalone === true) return true;

    const mm = typeof target.matchMedia === 'function' ? target.matchMedia.bind(target) : null;
    if (mm) {
      const modes = [
        '(display-mode: standalone)',
        '(display-mode: minimal-ui)',
        '(display-mode: fullscreen)',
      ];
      for (const query of modes) {
        try {
          if (mm(query).matches) return true;
        } catch (_err) {
          /* ignore unsupported media query */
        }
      }
    }

    const ref =
      target.referrer !== undefined
        ? target.referrer
        : typeof document !== 'undefined' && document
          ? document.referrer
          : '';
    return String(ref || '').startsWith('android-app://');
  }

  function isIosSafari(env) {
    const meta = getEnvMeta(env);
    if (!meta) return false;
    const isIosDevice =
      /iPad|iPhone|iPod/.test(meta.ua) || (meta.platform === 'MacIntel' && meta.maxTouchPoints > 1);
    if (!isIosDevice || !/Safari/i.test(meta.ua)) return false;
    return !IOS_NON_SAFARI_RE.test(meta.ua);
  }

  function detectGuideTarget(env) {
    const meta = getEnvMeta(env);
    if (!meta || !meta.ua || IN_APP_WEBVIEW_RE.test(meta.ua)) return null;
    const { ua, platform, maxTouchPoints } = meta;
    const isIosDevice =
      /iPad|iPhone|iPod/.test(ua) || (platform === 'MacIntel' && maxTouchPoints > 1);
    const isAndroidDevice = /Android/i.test(ua);

    if (isIosSafari(meta.target)) return 'ios-safari';
    if (isIosDevice && /CriOS\//i.test(ua)) return 'ios-chrome';
    if (
      !isIosDevice &&
      /Macintosh|Mac OS X/i.test(ua) &&
      /Safari/i.test(ua) &&
      !/Chrome|Chromium|CriOS|Edg|OPR|Firefox|FxiOS|DuckDuckGo|Brave/i.test(ua)
    ) {
      return 'macos-safari';
    }
    if (
      isAndroidDevice &&
      /(?:Chrome|Chromium|EdgA)\//i.test(ua) &&
      !/wv\)|SamsungBrowser|OPR|Firefox/i.test(ua)
    ) {
      return 'android-chrome';
    }
    if (
      !isIosDevice &&
      !isAndroidDevice &&
      /(?:Chrome|Chromium|Edg)\//i.test(ua) &&
      !/OPR|Opera|Firefox/i.test(ua)
    ) {
      return 'desktop-chrome';
    }
    return null;
  }

  function computeInstallState(opts) {
    const {
      standalone = false,
      installed = false,
      hasDeferredPrompt = false,
      iosSafari = false,
      guideTarget = null,
    } = opts || {};

    if (standalone || installed) return { visible: false, mode: 'installed', label: '' };
    if (hasDeferredPrompt) return { visible: true, mode: 'native', label: '安装应用' };
    if (iosSafari || guideTarget === 'ios-safari') {
      return { visible: true, mode: 'ios', label: '添加到主屏幕' };
    }
    if (guideTarget === 'ios-chrome') {
      return { visible: true, mode: 'ios-chrome', label: '添加到主屏幕' };
    }
    if (guideTarget === 'macos-safari') {
      return { visible: true, mode: 'macos-safari', label: '添加到程序坞' };
    }
    if (guideTarget === 'android-chrome') {
      return { visible: true, mode: 'android-chrome', label: '安装应用' };
    }
    if (guideTarget === 'desktop-chrome') {
      return { visible: true, mode: 'desktop-chrome', label: '安装应用' };
    }
    return { visible: false, mode: 'unsupported', label: '' };
  }

  function getInstallGuide(mode) {
    return INSTALL_GUIDES[mode] || null;
  }

  function renderGuide(titleEl, bodyEl, guide) {
    if (!guide) return;
    if (titleEl) titleEl.textContent = guide.title;
    if (!bodyEl || typeof document === 'undefined') return;

    bodyEl.textContent = '';
    const introP = document.createElement('p');
    introP.textContent = guide.intro;
    bodyEl.appendChild(introP);

    const list = document.createElement('ol');
    for (const segments of guide.steps) {
      const li = document.createElement('li');
      segments.forEach((seg, idx) => {
        if (!seg) return;
        if (idx % 2 === 1) {
          const strong = document.createElement('strong');
          strong.textContent = seg;
          li.appendChild(strong);
        } else {
          li.appendChild(document.createTextNode(seg));
        }
      });
      list.appendChild(li);
    }
    bodyEl.appendChild(list);

    const noteP = document.createElement('p');
    noteP.className = 'pwa-ios-note';
    noteP.textContent = guide.note;
    bodyEl.appendChild(noteP);
  }

  function registerServiceWorker() {
    if (typeof window === 'undefined' || typeof navigator === 'undefined') return;
    if (!('serviceWorker' in navigator)) return;
    const loc = window.location;
    if (!loc) return;
    const isSecure =
      loc.protocol === 'https:' || loc.hostname === 'localhost' || loc.hostname === '127.0.0.1';
    if (!isSecure) return;
    navigator.serviceWorker.register('./sw.js').catch(() => {});
  }

  function openDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute('open', '');
    }
  }

  function closeDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.close === 'function') {
      if (dialog.open) dialog.close();
    } else {
      dialog.removeAttribute('open');
    }
  }

  function getAriaLabel(mode) {
    if (mode === 'native') return '安装 JFFL 应用到桌面或主屏幕';
    if (mode === 'macos-safari') return '查看添加到程序坞步骤，将 JFFL 安装到桌面';
    if (mode === 'ios' || mode === 'ios-chrome') return '查看添加到主屏幕步骤，将 JFFL 安装到桌面';
    return '查看安装指引，将 JFFL 安装为独立应用';
  }

  function init() {
    if (typeof window === 'undefined' || typeof document === 'undefined') return null;

    registerServiceWorker();

    const btn = document.getElementById('pwa-install');
    const labelEl = document.getElementById('pwa-install-label');
    const iosDialog = document.getElementById('pwa-ios-dialog');
    const iosTitle = document.getElementById('pwa-ios-title');
    const guideBody =
      document.getElementById('pwa-guide-body') || document.querySelector('.pwa-ios-body');
    const iosClose = document.getElementById('pwa-ios-close');

    let deferredPrompt = window.__jfflDeferredPrompt || null;
    let installed = Boolean(window.__jfflAppInstalled);
    let currentState = computeInstallState({
      standalone: isStandalone(window),
      installed,
      hasDeferredPrompt: Boolean(deferredPrompt),
      iosSafari: isIosSafari(window),
      guideTarget: detectGuideTarget(window),
    });

    function sync() {
      currentState = computeInstallState({
        standalone: isStandalone(window),
        installed,
        hasDeferredPrompt: Boolean(deferredPrompt),
        iosSafari: isIosSafari(window),
        guideTarget: detectGuideTarget(window),
      });
      if (!btn) return currentState;
      btn.hidden = !currentState.visible;
      if (currentState.visible) {
        if (labelEl) labelEl.textContent = currentState.label;
        btn.setAttribute('aria-label', getAriaLabel(currentState.mode));
      }
      return currentState;
    }

    sync();

    const onPrompt = (event) => {
      if (typeof event.preventDefault === 'function') event.preventDefault();
      deferredPrompt = event;
      window.__jfflDeferredPrompt = event;
      sync();
    };
    const onInstalled = () => {
      installed = true;
      deferredPrompt = null;
      window.__jfflAppInstalled = true;
      window.__jfflDeferredPrompt = null;
      closeDialog(iosDialog);
      sync();
    };

    window.__jfflPwaOnPrompt = onPrompt;
    window.__jfflPwaOnInstalled = onInstalled;
    if (!('__jfflDeferredPrompt' in window)) {
      window.addEventListener('beforeinstallprompt', onPrompt);
      window.addEventListener('appinstalled', onInstalled);
    }

    if (typeof window.matchMedia === 'function') {
      try {
        const mq = window.matchMedia('(display-mode: standalone)');
        const onDisplayChange = () => sync();
        if (typeof mq.addEventListener === 'function')
          mq.addEventListener('change', onDisplayChange);
        else if (typeof mq.addListener === 'function') mq.addListener(onDisplayChange);
      } catch (_err) {
        /* ignore matchMedia listener errors */
      }
    }

    if (btn) {
      btn.addEventListener('click', async () => {
        if (currentState.mode === 'native' && deferredPrompt) {
          const promptEvent = deferredPrompt;
          deferredPrompt = null;
          window.__jfflDeferredPrompt = null;
          try {
            await promptEvent.prompt();
            const choice = await promptEvent.userChoice;
            if (choice && choice.outcome === 'accepted') installed = true;
          } catch (_err) {
            /* ignore dismissed or interrupted prompt */
          }
          sync();
          return;
        }
        const guide = getInstallGuide(currentState.mode);
        if (guide) {
          renderGuide(iosTitle, guideBody, guide);
          openDialog(iosDialog);
        }
      });
    }

    if (iosClose) iosClose.addEventListener('click', () => closeDialog(iosDialog));
    if (iosDialog) {
      iosDialog.addEventListener('click', (event) => {
        if (event.target === iosDialog) closeDialog(iosDialog);
      });
    }

    return { sync };
  }

  const api = {
    isStandalone,
    isIosSafari,
    detectGuideTarget,
    getInstallGuide,
    computeInstallState,
    init,
  };
  root.JFFLPwa = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;

  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
      init();
    }
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
